"""One gesture model per camera, made of independent gesture groups.

Gestures within a group (see :data:`GESTURE_GROUPS`) are mutually exclusive;
groups are independent. Each group head maps its input channels to the
probabilities of "none" and of each of its gestures:

1. Inputs are standardized per gesture (with its own recording's
   statistics), then pass through a per-(channel, gesture) affine gain and
   bias and a sigmoid. The gain's sign is the channel's direction for that
   gesture; the sigmoid saturates outliers.
2. Per-(channel, gesture) monotone splines with ``f(0) = 0`` and
   ``f(1) = 1`` (:class:`MonotoneMap`), fused with a convex (softmax)
   combination, give each gesture's *evidence* in [0, 1], monotone in every
   channel.
3. A softmax over "none" (logit 0) and each gesture's logit
   ``a_k * (e_k - b_k)`` makes the gestures compete, so at most one gesture
   per group can exceed 0.5. The threshold ``b_k`` lets a convex fusion act
   like an AND (high) or an OR (low) of its channels.

Combined gestures (e.g. BLINK_EITHER) are reported as the sum of their
components' probabilities. Gestures without training data are masked out of
the softmax and not reported; groups without any are skipped.

See :mod:`.train` for how the model is trained.
"""

from __future__ import annotations

import logging
import math
import os
import torch

from torch import Tensor, nn
from torch.nn import functional as F

from eyetek.common import get_gesture_model_paths
from eyetek.model.torch import SaveMixin

from .types import (
    COMBINED_GESTURES,
    GESTURE_GROUPS,
    Gesture,
    get_combined_gestures,
    get_gesture_group,
)


logger = logging.getLogger(__name__)


__all__ = [
    "GestureModel",
    "load_gesture_model",
    "load_gesture_models",
    "load_latest_gesture_models",
]


# Bumped whenever the model architecture or its inputs (the group
# extractors in data.py) change incompatibly
FORMAT_VERSION = 3


class MonotoneMap(nn.Module):
    """Independent piecewise-linear monotone maps [0, 1] -> [0, 1].

    Each channel (last dim) has ``bins`` equal-width bins. Bin increments are
    a softmax over learned logits, so they are positive and sum to one, which
    pins ``f(0) = 0`` and ``f(1) = 1`` exactly. Zero logits give the identity.
    """

    def __init__(self, num_channels: int, bins: int = 32):
        super().__init__()
        if bins < 2:
            raise ValueError("bins must be at least 2")
        self.num_channels = num_channels
        self.bins = bins
        self.logits = nn.Parameter(torch.zeros(num_channels, bins))

    def increments(self) -> Tensor:
        return F.softmax(self.logits, dim=-1)

    def knots(self) -> Tensor:
        """Curve values at the ``bins + 1`` bin edges, shape (C, bins + 1)."""
        cumulative = self.increments().cumsum(-1)

        # Write the endpoints explicitly so rounding cannot move them.
        zeros = torch.zeros_like(cumulative[:, :1])
        ones = torch.ones_like(cumulative[:, :1])
        return torch.cat((zeros, cumulative[:, :-1], ones), dim=-1)

    def forward(self, u: Tensor) -> Tensor:
        if u.shape[-1] != self.num_channels:
            raise ValueError(f"u must have {self.num_channels} channels")

        # Locate each sample's bin; u = 1 falls in the last bin with frac = 1.
        pos = u.clamp(0, 1) * self.bins
        index = pos.detach().floor().long().clamp(0, self.bins - 1)
        frac = pos - index

        # Index the flattened knot table with a per-channel offset.
        offset = torch.arange(self.num_channels, device=u.device)
        flat_index = index + offset * (self.bins + 1)
        knots = self.knots().reshape(-1)
        return torch.lerp(knots[flat_index], knots[flat_index + 1], frac)

    def smoothness_penalty(self) -> Tensor:
        """Sum of squared second differences of the per-bin slopes.

        Slopes are increments scaled by ``bins`` (identity slope = 1), which
        keeps the penalty's magnitude independent of the bin count. Smooth
        curvature costs little; bin-to-bin jaggedness costs a lot.
        """
        slopes = self.increments() * self.bins
        return slopes.diff(n=2, dim=-1).square().sum()


def _inv_softplus(y: float) -> float:
    return y + math.log(-math.expm1(-y))


class GroupHead(nn.Module):
    """Probabilities of "none" and each gesture of one group.

    See the module docstring. ``trained`` marks the gestures that had
    training data; the others get zero probability.
    """

    def __init__(
        self,
        num_channels: int,
        num_gestures: int,
        bins: int = 32,
        scale: float = 8.0,
    ):
        super().__init__()
        self.num_channels = num_channels
        self.num_gestures = num_gestures

        # Each gesture standardizes the inputs with the statistics of its own
        # recording (see set_input_stats), as a full-batch BatchNorm would
        # when trained on that recording alone
        self.register_buffer(
            "input_loc", torch.zeros(num_channels, num_gestures)
        )
        self.register_buffer(
            "input_scale", torch.ones(num_channels, num_gestures)
        )

        # Zero gains start every channel at a flat 0.5, so the sign of each
        # gain (the channel's direction) is chosen by the data, not the init.
        self.gain = nn.Parameter(torch.zeros(num_channels, num_gestures))
        self.bias = nn.Parameter(torch.zeros(num_channels, num_gestures))

        self.curves = MonotoneMap(num_channels * num_gestures, bins)
        self.mix_logits = nn.Parameter(torch.zeros(num_channels, num_gestures))

        # Each gesture's softmax logit: scale * (evidence - threshold)
        self.scale_logits = nn.Parameter(
            torch.full((num_gestures,), _inv_softplus(scale))
        )
        self.threshold = nn.Parameter(torch.full((num_gestures,), 0.5))

        self.register_buffer(
            "trained", torch.zeros(num_gestures, dtype=torch.bool)
        )

    @torch.no_grad()
    def set_input_stats(self, k: int, x: Tensor, eps: float = 1e-5):
        """Standardize gesture ``k``'s inputs with the statistics of ``x``
        (its own recording's rows)."""
        self.input_loc[:, k] = x.mean(0)
        self.input_scale[:, k] = (x.var(0, unbiased=False) + eps).sqrt()

    def mix_weights(self) -> Tensor:
        """Convex fusion weights, shape (channels, gestures)."""
        return F.softmax(self.mix_logits, dim=0)

    def normalized_inputs(self, x: Tensor) -> Tensor:
        """Inputs squashed to (0, 1) per gesture, shape (batch, C, K)."""
        if x.ndim != 2 or x.shape[1] != self.num_channels:
            raise ValueError(f"x must have shape (batch, {self.num_channels})")
        x = (x.unsqueeze(-1) - self.input_loc) / self.input_scale
        return torch.sigmoid(x * self.gain + self.bias)

    def evidence(self, x: Tensor) -> Tensor:
        """Each gesture's monotone evidence in [0, 1], shape (batch, K)."""
        u = self.normalized_inputs(x)
        g = self.curves(u.reshape(len(x), -1)).reshape(u.shape)
        return (g * self.mix_weights()).sum(dim=1)

    def logits(self, evidence: Tensor) -> Tensor:
        """Softmax logits of none (0) and each gesture, shape (batch, 1 + K).

        Untrained gestures get -inf.
        """
        scale = F.softplus(self.scale_logits)
        z = scale * (evidence - self.threshold)
        z = z.masked_fill(~self.trained, float("-inf"))
        return torch.cat((torch.zeros_like(z[:, :1]), z), dim=1)

    def forward(self, x: Tensor) -> Tensor:
        """Probabilities of none and each gesture, shape (batch, 1 + K)."""
        return F.softmax(self.logits(self.evidence(x)), dim=1)


class GestureModel(SaveMixin, nn.Module):
    """A camera's gesture model: one :class:`GroupHead` per gesture group."""

    def __init__(self, groups: dict[str, int], bins: int = 32):
        """``groups`` maps each group's name to its input channel count."""
        super().__init__()

        # Save constructor settings with weights for reconstruction.
        self.model_kwargs = {"groups": dict(groups), "bins": bins}

        self.groups = {name: get_gesture_group(name) for name in groups}
        self.heads = nn.ModuleDict(
            {
                name: GroupHead(
                    num_channels, len(self.groups[name].gestures), bins
                )
                for name, num_channels in groups.items()
            }
        )

    def save(self, model_path, save_json=False, **data):
        """Save weights, constructor settings, groups, and a format version."""
        data["format_version"] = FORMAT_VERSION
        data["groups"] = {
            name: [g.name for g in group.gestures]
            for name, group in self.groups.items()
        }
        super().save(model_path, save_json=save_json, **data)

    def trained_gestures(self, group=None) -> list[Gesture]:
        """Gestures that had training data (in one group, or all)."""
        names = [get_gesture_group(group).name] if group else self.heads
        return [
            g
            for name in names
            for g, trained in zip(
                self.groups[name].gestures, self.heads[name].trained.tolist()
            )
            if trained
        ]

    def trained_groups(self) -> list:
        """Groups with at least one trained gesture."""
        return [
            group
            for name, group in self.groups.items()
            if self.heads[name].trained.any()
        ]

    def output_gestures(self, group) -> list[Gesture]:
        """What :meth:`gesture_probs` reports for a group: its trained
        gestures and the combined gestures with a trained component."""
        trained = self.trained_gestures(group)
        combined = [
            g
            for g in get_combined_gestures(group)
            if any(c in trained for c in COMBINED_GESTURES[g])
        ]
        return trained + combined

    def gesture_probs(self, group, x: Tensor) -> dict[Gesture, Tensor]:
        """Each output gesture's probability for a group, shape (batch,)."""
        group = get_gesture_group(group)
        head = self.heads[group.name]
        probs = head(x)
        out = {
            g: probs[:, 1 + i]
            for i, g in enumerate(group.gestures)
            if head.trained[i]
        }
        for g in get_combined_gestures(group):
            parts = [out[c] for c in COMBINED_GESTURES[g] if c in out]
            if parts:
                out[g] = torch.stack(parts).sum(0).clamp(0, 1)
        return out


def _get_device(device=None):
    # Use GPU if available
    if not device:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if isinstance(device, str):
        assert device in ("cpu", "cuda")
        device = torch.device(device)
    return device


def _check_model_data(data):
    """Reason the checkpoint can't be used, or None."""
    if data.get("format_version") != FORMAT_VERSION:
        return "outdated gesture model"
    registry = {
        group.name: [g.name for g in group.gestures]
        for group in GESTURE_GROUPS
    }
    for name, gestures in data.get("groups", {}).items():
        if registry.get(name) != gestures:
            return f"gesture group {name} has changed"
    return None


def load_gesture_model(model_path, device=None):
    """Load a camera's gesture model: ``(model, data)``.

    Raises ValueError for checkpoints that can't be used (e.g. per-gesture
    models from earlier versions); those need retraining from recordings.
    """
    device = _get_device(device)
    data = torch.load(model_path, map_location=device, weights_only=True)
    reason = _check_model_data(data)
    if reason:
        raise ValueError(f"{model_path}: {reason}")
    model = GestureModel(**data.pop("kwargs"))
    model.load_state_dict(data.pop("model"))
    model.to(device).eval()
    data["path"] = os.fspath(model_path)
    return model, data


def load_gesture_models(model_paths, device=None):
    """Load the newest usable model of each camera among ``model_paths``.

    Returns ``{cam_uid: (model, data)}``. Unusable files are skipped with a
    warning, so a mix of old and new models is fine.
    """
    newest = {}
    for path in model_paths:
        try:
            model, data = load_gesture_model(path, device=device)
        except (ValueError, KeyError, RuntimeError) as e:
            logger.warning("Skipping gesture model: %s", e)
            continue
        cam_uid = data["cam_uid"]
        if (
            cam_uid not in newest
            or data["time_ms"] > newest[cam_uid][1]["time_ms"]
        ):
            newest[cam_uid] = (model, data)

    for cam_uid, (_, data) in newest.items():
        logger.info(
            "Loaded gesture model for camera %s: %s", cam_uid, data["path"]
        )
    return newest


def load_latest_gesture_models(device=None):
    """Load the newest model of each camera from the gesture directory."""

    # Skip checkpoints from earlier model architectures (e.g. the former
    # per-gesture models) without constructing them
    paths = []
    for path in get_gesture_model_paths():
        data = torch.load(path, map_location="cpu", weights_only=True)
        if data.get("format_version") == FORMAT_VERSION:
            paths.append(path)

    return load_gesture_models(paths, device=device)


def gesture_model_name(cam_uid, time_s):
    return f"gestures_{cam_uid[:6]}_{int(time_s)}.pt"


def default_model_path(out_path, cam_uid, time_s):
    """``out_path`` itself, or an auto-named file when it's a directory."""
    out_path = os.path.expanduser(os.fspath(out_path))
    if os.path.isdir(out_path):
        out_path = os.path.join(out_path, gesture_model_name(cam_uid, time_s))
    return out_path
