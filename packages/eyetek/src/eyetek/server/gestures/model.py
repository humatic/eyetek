"""Monotonic, range-preserving mapping from gesture signals to [0, 1].

Targets are sharp pulses while the human imitation is a wider, time-shifted
plateau. Pointwise losses (MSE, Gaussian NLL) learn ``E[y|x]`` and therefore
shrink the peak. Instead:

1. The output is bounded by construction: inputs pass through an affine
   BatchNorm and a sigmoid, then per-channel monotone splines with
   ``f(0) = 0`` and ``f(1) = 1`` (:class:`MonotoneMap`), and are fused with
   a convex (softmax) combination.
2. A pointwise loss learns direction, channel selection, and timing, while
   a robust range term (see :func:`range_loss`) pulls the prediction's
   lowest and highest tails out to 0 and 1.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from os import PathLike
from typing import Callable, Sequence

import numpy as np
import os
import rich
import time
import torch

from torch import Tensor, nn
from torch.nn import functional as F
from torch.optim.lr_scheduler import OneCycleLR

from eyetek.common import get_gesture_dir, get_gesture_model_paths
from eyetek.server.data_loader import load_raw_data
from eyetek.server.model.torch import SaveMixin

from .types import (
    Gesture,
    as_gesture,
    HEAD_TILT_EITHER_DEPENDS,
    BLINK_EITHER_DEPENDS,
    )
from .data import get_extractor, get_camera_data


logger = logging.getLogger(__name__)


__all__ = [
    "train_on_demand",
    "load_gesture_models",
    "load_latest_gesture_models",
    ]


# Bumped whenever the model architecture changes incompatibly
FORMAT_VERSION = 2


@dataclass(frozen=True)
class DataSplit:
    """Channel-last tensors; an unsplit dataset has empty test tensors."""

    x_train: Tensor
    y_train: Tensor
    x_test: Tensor
    y_test: Tensor


def _as_2d_tensor(
    values: np.ndarray | Tensor, name: str, dtype: torch.dtype
) -> Tensor:
    tensor = torch.as_tensor(values, dtype=dtype)
    if tensor.ndim == 1:
        tensor = tensor.unsqueeze(-1)
    if tensor.ndim != 2:
        raise ValueError(
            f"{name} must have shape (samples, channels), "
            f"got {tuple(tensor.shape)}"
        )
    return tensor


def load_data(
    data_paths: str | PathLike[str] | Sequence[str | PathLike[str]],
    extractor: Callable,
    test_ratio: float = 0.0,
    *,
    dtype: torch.dtype = torch.float32,
    device: torch.device | str | None = None,
) -> DataSplit:
    """Extract, concatenate, and chronologically split one or more files.

    The last ``ceil(test_ratio * N)`` samples become testing data. This avoids
    leakage between adjacent time samples.
    """
    if not 0.0 <= test_ratio < 1.0:
        raise ValueError(
            "test_ratio must be in [0, 1); "
            "a non-empty training set is required"
        )
    paths = (
        [data_paths]
        if isinstance(data_paths, (str, PathLike))
        else list(data_paths)
    )
    if not paths:
        raise ValueError("data_paths cannot be empty")

    # Align channels before joining recordings into a single training stream.
    signals, targets = [], []
    channel_shape = None
    for path in paths:
        _timestamps, sig, targ = extractor(str(path))
        x, y = _as_2d_tensor(sig, "signal", dtype), _as_2d_tensor(
            targ, "target", dtype
        )
        if len(x) != len(y):
            raise ValueError(
                f"{path}: signal has {len(x)} samples but target has {len(y)}"
            )
        if (
            channel_shape is not None
            and (x.shape[1], y.shape[1]) != channel_shape
        ):
            raise ValueError(
                "all files must have the same signal and target channel counts"
            )
        channel_shape = (x.shape[1], y.shape[1])
        signals.append(x)
        targets.append(y)
    x_all, y_all = torch.cat(signals), torch.cat(targets)

    if len(x_all) < 2:
        raise ValueError("at least two aligned samples are required")

    # Reserve the chronological tail as test data.
    test_count = int(np.ceil(len(x_all) * test_ratio))
    split_at = len(x_all) - test_count
    result = DataSplit(
        x_all[:split_at], y_all[:split_at], x_all[split_at:], y_all[split_at:]
    )
    return (
        DataSplit(*(v.to(device) for v in result.__dict__.values()))
        if device
        else result
    )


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


def tail_means(values: Tensor, fraction: float) -> tuple[Tensor, Tensor]:
    """Mean of the lowest and highest ``fraction`` of samples, per output.

    A robust stand-in for min/max: a few glitch samples barely move it, and
    unlike a single quantile, every sample in the tail receives gradient.
    """
    k = max(1, int(round(fraction * len(values))))
    floor = values.topk(k, dim=0, largest=False).values.mean(0)
    peak = values.topk(k, dim=0).values.mean(0)
    return floor, peak


def range_loss(prediction: Tensor, tail_fraction: float = 0.05) -> Tensor:
    """Penalize prediction tails that fall short of 0 (floor) and 1 (peak).

    This counters the pointwise loss's tendency to shrink peaks toward
    ``E[y|x]``. ``tail_fraction`` must be smaller than the fraction of time
    the gesture is actually held, or non-peak samples get pushed to 1.
    """
    floor, peak = tail_means(prediction, tail_fraction)
    return (floor.square() + (1 - peak).square()).mean()


class MonotonicRangeModel(SaveMixin, nn.Module):
    """Input BN -> sigmoid -> per-channel MonotoneMap -> convex fusion.

    For each output ``o``: ``y_o = sum_i w_io * g_io(sigmoid(bn(x)_i))``
    with ``w_o = softmax(mix_logits[:, o])``. Each ``g_io`` maps [0, 1] onto
    [0, 1], so ``y_o`` stays in [0, 1] and is monotone in every channel.

    The affine BN learns each channel's location, width, and direction (a
    negative gain flips it); the sigmoid saturates outliers instead of letting
    them stretch the range. Direction is shared across outputs per input.
    """

    def __init__(
        self,
        num_channels_in: int,
        num_channels_out: int = 1,
        bins: int = 32,
    ):
        super().__init__()

        # Save constructor settings with weights for reconstruction.
        self.model_kwargs = {
            "num_channels_in": num_channels_in,
            "num_channels_out": num_channels_out,
            "bins": bins,
        }
        self.num_channels_in = num_channels_in
        self.num_channels_out = num_channels_out

        # Zero gains start every channel at a flat 0.5, so the sign of each
        # gain (the channel's direction) is chosen by the data, not the init.
        self.input_norm = nn.BatchNorm1d(num_channels_in, affine=True)
        nn.init.zeros_(self.input_norm.weight)

        self.curves = MonotoneMap(num_channels_in * num_channels_out, bins)
        self.mix_logits = nn.Parameter(
            torch.zeros(num_channels_in, num_channels_out)
        )

    def save(self, model_path, save_json=False, **data):
        """Save weights, constructor settings, and a checkpoint version."""
        data["format_version"] = FORMAT_VERSION
        super().save(model_path, save_json=save_json, **data)

    def mix_weights(self) -> Tensor:
        """Convex fusion weights, shape (inputs, outputs)."""
        return F.softmax(self.mix_logits, dim=0)

    def normalized_inputs(self, x: Tensor) -> Tensor:
        """Per-channel inputs squashed to (0, 1), shape (batch, inputs)."""
        return torch.sigmoid(self.input_norm(x))

    def forward(self, x: Tensor) -> Tensor:
        if x.ndim != 2 or x.shape[1] != self.num_channels_in:
            raise ValueError(
                f"x must have shape (batch, {self.num_channels_in})"
            )
        u = self.normalized_inputs(x).unsqueeze(-1)
        u = u.expand(-1, -1, self.num_channels_out)
        g = self.curves(u.reshape(len(x), -1)).reshape(u.shape)
        y = (g * self.mix_weights()).sum(dim=1)

        # Only floating-point rounding can leave [0, 1]; trim it at inference.
        if not self.training:
            y = y.clamp(0, 1)
        return y

    def loss(
        self,
        x: Tensor,
        target: Tensor,
        *,
        range_weight: float = 1.0,
        tail_fraction: float = 0.05,
        smoothness_weight: float = 1e-2,
    ) -> Tensor:
        """Pointwise MSE plus range and smoothness regularizers.

        The pointwise term is what learns direction, channel selection, and
        timing, but on its own it shrinks peaks toward ``E[y|x]``. The range
        term pulls the robust tails of the prediction out to 0 and 1.
        """
        prediction = self(x)
        loss = F.mse_loss(prediction, target)
        loss = loss + range_weight * range_loss(prediction, tail_fraction)
        loss = loss + smoothness_weight * self.curves.smoothness_penalty()
        return loss


@torch.no_grad()
def evaluate(
    model: MonotonicRangeModel,
    x: Tensor,
    y: Tensor,
    tail_fraction: float = 0.05,
) -> dict[str, float]:
    """Pointwise and floor/peak metrics (eval mode)."""
    if len(x) == 0:
        return {}

    was_training = model.training
    model.eval()
    prediction = model(x)
    model.train(was_training)

    # Peaks should reach ~1 and baselines ~0 when the range is right.
    pred_floor, pred_peak = tail_means(prediction, tail_fraction)
    target_floor, target_peak = tail_means(y, tail_fraction)
    return {
        "mse": float(F.mse_loss(prediction, y)),
        "mae": float((prediction - y).abs().mean()),
        "range": float(range_loss(prediction, tail_fraction)),
        "pred_floor": float(pred_floor.mean()),
        "pred_peak": float(pred_peak.mean()),
        "target_floor": float(target_floor.mean()),
        "target_peak": float(target_peak.mean()),
    }


@torch.no_grad()
def check_curves(model: MonotonicRangeModel, n: int = 1001) -> dict:
    """Verify each learned curve on a [0, 1] grid: exact endpoints, monotone."""
    grid = torch.linspace(0, 1, n, device=model.curves.logits.device)
    curves = model.curves(grid[:, None].expand(-1, model.curves.num_channels))
    return {
        "max_endpoint_error": float(
            torch.maximum(curves[0].abs(), (curves[-1] - 1).abs()).max()
        ),
        "monotone": bool((curves.diff(dim=0) >= 0).all()),
        "min_output": float(curves.min()),
        "max_output": float(curves.max()),
    }


def fit(
    model: MonotonicRangeModel,
    data: DataSplit,
    *,
    steps: int = 1000,
    learning_rate: float = 0.05,
    range_weight: float = 5.0,
    tail_fraction: float = 0.05,
    smoothness_weight: float = 1e-2,
    progress=None,
    verbose: bool = True,
) -> list[dict[str, float]]:
    """Full-batch training of :meth:`MonotonicRangeModel.loss`.

    Full batches make the tail means and BN statistics exact for the training
    set. ``learning_rate`` is the peak OneCycleLR rate; ``progress(step,
    steps)`` is called after each update. Parameters with
    ``requires_grad=False`` (e.g. frozen curves) are left untouched.
    """
    if (
        steps < 1
        or learning_rate <= 0
        or range_weight < 0
        or not 0 < tail_fraction < 0.5
        or smoothness_weight < 0
    ):
        raise ValueError("invalid training hyperparameter")
    if len(data.x_train) < 2:
        raise ValueError("training data must contain at least two samples")

    device = next(model.parameters()).device
    x_train, y_train = data.x_train.to(device), data.y_train.to(device)
    x_test, y_test = data.x_test.to(device), data.y_test.to(device)

    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.Adam(params, lr=learning_rate)
    scheduler = OneCycleLR(
        optimizer, max_lr=learning_rate, total_steps=steps
    )

    history = []
    report_every = max(1, steps // 10)
    for step in range(steps):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        loss = model.loss(
            x_train,
            y_train,
            range_weight=range_weight,
            tail_fraction=tail_fraction,
            smoothness_weight=smoothness_weight,
        )
        loss.backward()
        optimizer.step()
        scheduler.step()
        if progress:
            progress(step, steps)

        if step == 0 or (step + 1) % report_every == 0:
            train = evaluate(model, x_train, y_train, tail_fraction)
            record = {
                "step": float(step + 1),
                "train_mse": train["mse"],
                "floor": train["pred_floor"],
                "peak": train["pred_peak"],
            }
            test = evaluate(model, x_test, y_test, tail_fraction)
            if test:
                record["test_mse"] = test["mse"]
            history.append(record)
            if verbose:
                print(record)
    return history


def train_on_demand(
        data_paths,
        out_model_path,
        cam_uid,
        gesture,
        progress=None,
        verbose=True,
        ):

    if isinstance(gesture, Gesture):
        gesture = gesture.name
    if not isinstance(gesture, str):
        raise TypeError('Gesture enum or string expected')

    extractor = get_extractor(gesture, cam_uid=cam_uid)
    data = load_data(data_paths, extractor, test_ratio=0)
    x = data.x_train
    y = data.y_train
    model = MonotonicRangeModel(
        num_channels_in=x.shape[1],
        num_channels_out=y.shape[1],
        )
    fit(
        model,
        data,
        progress=progress,
        verbose=verbose,
        )
    result = evaluate(model, x, y)
    err = result["mae"]
    rich.print(f"Final MAE: {err:.4f}")

    # Save model
    if os.path.isdir(out_model_path):
        # Auto-name the output model
        err_str = str(int(1000*err)).zfill(5)
        cam_str = cam_uid[:6]
        model_name = f"{gesture}_{cam_str}_{int(time.time())}_{err_str}.pt"
        out_model_path = os.path.join(out_model_path, model_name)
    model.save(
        out_model_path,
        err=err,
        cam_uid=cam_uid,
        gesture=gesture,
        )

    return out_model_path


def load_gesture_models(model_paths, gestures=None, device=None):

    # Get set of valid gesture names
    gestures = {as_gesture(x) for x in (gestures or [])}
    if Gesture.HEAD_TILT_EITHER in gestures:
        gestures |= set(HEAD_TILT_EITHER_DEPENDS)
    if Gesture.BLINK_EITHER in gestures:
        gestures |= set(BLINK_EITHER_DEPENDS)
    gesture_names = {g.name for g in gestures}

    # Validate device (use GPU if available)
    if not device:
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
    if isinstance(device, str):
        assert device in ('cpu', 'cuda')
        device = torch.device(device)

    loaded = []
    for path in model_paths:
        model, data = MonotonicRangeModel.load(path, device=device)

        if gesture_names and data["gesture"] not in gesture_names:
            continue

        if data.get("format_version") != FORMAT_VERSION:
            logger.warning("Skipping outdated gesture model: %s", path)
            continue

        logger.info("Loaded gesture model: %s", path)
        loaded.append((model, data))

    model_tups = [
        (model, data["cam_uid"], data["gesture"]) for model, data in loaded]

    for model, _, _ in model_tups:
        model.eval()

    return model_tups


def load_latest_gesture_models(gestures=None, device=None):

    # Scan all models for latest camera-gesture pairs, skipping checkpoints
    # from earlier model architectures that can no longer be loaded
    latest = {}
    for path in get_gesture_model_paths():
        data = torch.load(path, weights_only=True)
        key = (data['cam_uid'], data['gesture'])
        latest[key] = path

    return load_gesture_models(
        list(latest.values()), gestures=gestures, device=device)


def manual_train(data_path, save=False, show=True):

    import matplotlib.pyplot as plt

    raw_data = load_raw_data(data_path)[0]
    cam_uid = get_camera_data(raw_data)[0]
    meta = raw_data.data["meta"]
    gesture = meta["extra"]["settings"]["gesture_type"]
    rich.print("cam_uid:", cam_uid)
    rich.print("gesture:", gesture)

    # Hold out the chronological tail for validation
    extractor = get_extractor(gesture, cam_uid=cam_uid)
    data = load_data(data_path, extractor, test_ratio=0.25)
    num_in, num_out = data.x_train.shape[1], data.y_train.shape[1]

    model = MonotonicRangeModel(num_in, num_out)
    fit(model, data)

    # Identity-map baseline: same loss, but the curves stay frozen at the
    # identity, so only BN + sigmoid + fusion are learned
    baseline = MonotonicRangeModel(**model.model_kwargs)
    baseline.curves.logits.requires_grad_(False)
    fit(baseline, data, verbose=False)

    rich.print("Curve checks:", check_curves(model))
    rich.print("Fusion weights:", model.mix_weights().tolist())
    rich.print("BN gains (sign = direction):", model.input_norm.weight.tolist())  # noqa: E501
    for name, m in (("identity", baseline), ("trained", model)):
        rich.print(f"Held-out ({name}):", evaluate(m, data.x_test, data.y_test))  # noqa: E501

    # Scatter normalized input vs target (timing hysteresis shows as loops),
    # with the learned curve and the identity map overlaid
    model.eval()
    with torch.no_grad():
        u = model.normalized_inputs(data.x_test)
        grid = torch.linspace(0, 1, 201)
        curves = model.curves(grid[:, None].expand(-1, model.curves.num_channels))  # noqa: E501
        curves = curves.reshape(len(grid), num_in, num_out)[..., 0]
        pred = model(data.x_test)[:, 0]
        pred_baseline = baseline.eval()(data.x_test)[:, 0]
    y = data.y_test[:, 0]

    shown = min(num_in, 9)
    cols = int(np.ceil(np.sqrt(shown)))
    rows = int(np.ceil(shown / cols))
    fig, axes = plt.subplots(rows, cols, squeeze=False, figsize=(4 * cols, 4 * rows))  # noqa: E501
    for i, ax in enumerate(axes.flat):
        if i >= shown:
            ax.set_visible(False)
            continue
        ax.plot(u[:, i], y, '.', alpha=0.2, markersize=2, label='data')
        ax.plot(grid, curves[:, i], 'r-', label='learned')
        ax.plot([0, 1], [0, 1], 'k--', linewidth=0.8, label='identity')
        ax.set_title(f"channel {i} (w={float(model.mix_weights()[i, 0]):.2f})")
        ax.set_xlabel("normalized input")
        ax.set_ylabel("target")
    axes.flat[0].legend()
    fig.suptitle(f"{gesture}: input vs target (held-out)")
    fig.tight_layout()

    # Held-out predictions: peaks should reach ~1 and baselines ~0
    fig, ax = plt.subplots(figsize=(14, 4))
    ax.plot(y, 'k-', linewidth=1, label='target')
    ax.plot(pred_baseline, '-', alpha=0.7, label='identity')
    ax.plot(pred, '-', alpha=0.9, label='trained')
    ax.set_ylim(-0.05, 1.05)
    ax.legend()
    ax.set_title(f"{gesture}: held-out predictions")
    fig.tight_layout()

    # Despiking check on the whole recording (before target alignment):
    # raw vs filtered inputs, and the model's response to each. Live
    # inference sees the raw signal, so spikes left there reach the output.
    cam_data = get_camera_data(raw_data, cam_uid=cam_uid)[1]
    ts, raw_sig = extractor.extract_from_cam_data(cam_data)
    clean_sig = extractor.despike(ts, raw_sig)
    with torch.no_grad():
        raw_pred = model(torch.as_tensor(raw_sig, dtype=torch.float32))[:, 0]
        clean_pred = model(torch.as_tensor(clean_sig, dtype=torch.float32))[:, 0]  # noqa: E501
    t = (ts - ts[0]) / 1000
    fig, axes = plt.subplots(2, 1, sharex=True, figsize=(14, 6))
    for i in range(min(num_in, 9)):
        line, = axes[0].plot(t, raw_sig[:, i], alpha=0.4, linewidth=0.8)
        axes[0].plot(t, clean_sig[:, i], color=line.get_color(), label=f"channel {i}")  # noqa: E501
    axes[0].set_ylabel("input (faint = raw)")
    axes[0].legend()
    axes[1].plot(t, raw_pred, alpha=0.5, label='raw input')
    axes[1].plot(t, clean_pred, label='despiked input')
    axes[1].set_ylim(-0.05, 1.05)
    axes[1].set_ylabel("prediction")
    axes[1].set_xlabel("time (s)")
    axes[1].legend()
    fig.suptitle(f"{gesture}: despiking")
    fig.tight_layout()

    if show:
        plt.show()

    if save:
        out_model_path = train_on_demand(
            data_path, get_gesture_dir(), cam_uid, gesture)
        rich.print(out_model_path)


def _test():

    # Laptop
    data_paths = [
        # "~/Transient/20260201 - PRC - Moonshot/Data/record_1791243327340",  # PUCKER
        ]

    # Desktop
    data_paths = [
        "~/.local/share/eyetek/gesture/record_1791150789757",  # BLINK_BOTH
        "~/.local/share/eyetek/gesture/record_1791150860056",  # BLINK_LEFT
        "~/.local/share/eyetek/gesture/record_1791150926221",  # BLINK_RIGHT
        "~/.local/share/eyetek/gesture/record_1791150998256",  # BROWS_DOWN
        "~/.local/share/eyetek/gesture/record_1791151063492",  # BROWS_UP
        "~/.local/share/eyetek/gesture/record_1791151275392",  # PUCKER
        "~/.local/share/eyetek/gesture/record_1791151528280",  # SMILE
        "~/.local/share/eyetek/gesture/record_1791151594815",  # SMIRK_LEFT
        "~/.local/share/eyetek/gesture/record_1791151660092",  # SMIRK_RIGHT
        "~/.local/share/eyetek/gesture/record_1791239046663",  # HEAD_TILT_LEFT
        "~/.local/share/eyetek/gesture/record_1791239110584",  # HEAD_TILT_RIGHT
        "~/.local/share/eyetek/gesture/record_1791239785029",  # HEAD_NOD_DOWN
        "~/.local/share/eyetek/gesture/record_1791239909212",  # HEAD_NOD_UP
        "~/.local/share/eyetek/gesture/record_1791239977663",  # HEAD_TURN_LEFT
        "~/.local/share/eyetek/gesture/record_1791240058325",  # HEAD_TURN_RIGHT
        "~/.local/share/eyetek/gesture/record_1791565143611",  # SHOULDER_UP_BOTH
        "~/.local/share/eyetek/gesture/record_1791565346748",  # SHOULDER_UP_LEFT
        "~/.local/share/eyetek/gesture/record_1791565563721",  # SHOULDER_UP_RIGHT
        ]

    for p in data_paths:
        p = os.path.expanduser(p)
        manual_train(p, save=True, show=False)


if __name__ == '__main__':
    _test()
