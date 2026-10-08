"""Monotonic, range-preserving mapping from gesture signals to [0, 1].

Targets are sharp pulses while the human imitation is a wider, time-shifted
plateau. Pointwise losses (MSE, Gaussian NLL) learn ``E[y|x]`` and therefore
shrink the peak and invent curvature to absorb timing error. Instead:

1. The output range is guaranteed by construction: inputs are normalized to
   [0, 1] by :class:`RunningRange`, mapped through per-channel monotone
   splines with ``f(0) = 0`` and ``f(1) = 1`` (:class:`MonotoneMap`), and
   fused with a convex (softmax) combination.
2. Training uses a timing-tolerant loss: MSE between the sorted predictions
   and the sorted targets (see :func:`sorted_mse`).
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
from eyetek.server.gestures.data import Gesture, get_extractor, get_camera_data
from eyetek.server.model.torch import SaveMixin


logger = logging.getLogger(__name__)


__all__ = [
    "train_on_demand",
    "load_gesture_models",
    "load_latest_gesture_models",
    ]


# Checkpoints saved before the range-preserving model used version 1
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


class RunningRange(nn.Module):
    """Normalize each channel (last dim) to [0, 1] using its observed range.

    In training mode the stored min/max are widened by each batch; in eval
    mode they are frozen. A small margin is trimmed from both ends so the
    extremes saturate at exactly 0 and 1.

    Known tradeoff: a single glitch sample sets the range permanently, so
    filter outliers from the training data.
    """

    def __init__(
        self,
        num_channels: int,
        margin: float = 0.005,
        eps: float = 1e-6,
    ):
        super().__init__()
        if not 0.0 <= margin < 0.5:
            raise ValueError("margin must be in [0, 0.5)")
        self.margin = margin
        self.eps = eps
        self.register_buffer("run_min", torch.full((num_channels,), np.inf))
        self.register_buffer("run_max", torch.full((num_channels,), -np.inf))

    @torch.no_grad()
    def reset(self):
        self.run_min.fill_(np.inf)
        self.run_max.fill_(-np.inf)

    def forward(self, x: Tensor) -> Tensor:
        if self.training:
            # The range only ever widens; gradients never flow into it.
            with torch.no_grad():
                flat = x.reshape(-1, x.shape[-1])
                torch.minimum(self.run_min, flat.amin(0), out=self.run_min)
                torch.maximum(self.run_max, flat.amax(0), out=self.run_max)
        elif not torch.isfinite(self.run_min).all():
            raise RuntimeError("RunningRange has not seen any training data")

        width = self.run_max - self.run_min
        lo = self.run_min + self.margin * width
        hi = self.run_max - self.margin * width
        return ((x - lo) / (hi - lo).clamp_min(self.eps)).clamp(0, 1)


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


def sorted_mse(prediction: Tensor, target: Tensor) -> Tensor:
    """MSE between the sorted predictions and sorted targets (per output).

    Fully time-invariant: it compares value distributions, so timing and
    width mismatches between the imitation and target pulses are ignored.
    Caveat: it is biased by duty cycle. Inputs dwell near their peak longer
    than the sharp targets do, which pushes the curve toward concavity.
    """
    return F.mse_loss(prediction.sort(0).values, target.sort(0).values)


class MonotonicRangeModel(SaveMixin, nn.Module):
    """RunningRange -> per-channel MonotoneMap -> convex channel fusion.

    For each output ``o``: ``y_o = sum_i w_io * g_io(u_io)`` with
    ``w_o = softmax(mix_logits[:, o])``. Each ``g_io`` maps [0, 1] onto
    [0, 1], so ``y_o`` stays in [0, 1] and is monotone in every channel.

    ``direction`` (+1/-1 per input/output pair) flips ``u -> 1 - u`` for
    inputs that decrease as the target increases. It is a buffer set from
    training data by :meth:`calibrate`, not learned by gradient descent.
    """

    def __init__(
        self,
        num_channels_in: int,
        num_channels_out: int = 1,
        bins: int = 32,
        margin: float = 0.005,
    ):
        super().__init__()

        # Save constructor settings with weights for reconstruction.
        self.model_kwargs = {
            "num_channels_in": num_channels_in,
            "num_channels_out": num_channels_out,
            "bins": bins,
            "margin": margin,
        }
        self.num_channels_in = num_channels_in
        self.num_channels_out = num_channels_out

        shape = (num_channels_in, num_channels_out)
        self.input_range = RunningRange(num_channels_in, margin=margin)
        self.curves = MonotoneMap(num_channels_in * num_channels_out, bins)
        self.mix_logits = nn.Parameter(torch.zeros(shape))
        self.register_buffer("direction", torch.ones(shape))

    def save(self, model_path, save_json=False, **data):
        """Save weights, constructor settings, and a checkpoint version."""
        data["format_version"] = FORMAT_VERSION
        super().save(model_path, save_json=save_json, **data)

    def mix_weights(self) -> Tensor:
        """Convex fusion weights, shape (inputs, outputs)."""
        return F.softmax(self.mix_logits, dim=0)

    def oriented_inputs(self, x: Tensor) -> Tensor:
        """Normalized inputs per input/output pair, (batch, inputs, outputs).

        Values increase with the target; any ``direction`` flip is applied.
        """
        u = self.input_range(x).unsqueeze(-1)
        u = u.expand(-1, -1, self.num_channels_out)
        return torch.where(self.direction > 0, u, 1 - u)

    @torch.no_grad()
    def calibrate(self, x: Tensor, y: Tensor):
        """Set range, direction, and initial fusion weights from training data.

        Direction is the sign of each input/target Pearson correlation. The
        sorted loss is blind to which channel is informative (any channel can
        be warped to match the target distribution), so fusion weights start
        proportional to ``r**2`` to favor channels that actually track it.
        """
        was_training = self.training
        self.input_range.reset()
        self.input_range.train()
        self.input_range(x)
        self.input_range.train(was_training)

        xc, yc = x - x.mean(0), y - y.mean(0)
        cov = xc.T @ yc / len(x)
        scale = xc.std(0, unbiased=False)[:, None] * yc.std(
            0, unbiased=False
        )[None, :]
        r = cov / scale.clamp_min(1e-12)
        self.direction.copy_(torch.where(r < 0, -1.0, 1.0))
        self.mix_logits.copy_(torch.log(r.square().clamp_min(1e-6)))

    def forward(self, x: Tensor) -> Tensor:
        if x.ndim != 2 or x.shape[1] != self.num_channels_in:
            raise ValueError(
                f"x must have shape (batch, {self.num_channels_in})"
            )
        u = self.oriented_inputs(x)
        batch = len(x)
        g = self.curves(u.reshape(batch, -1)).reshape(u.shape)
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
        smoothness_weight: float = 1e-2,
        pointwise_weight: float = 0.0,
    ) -> Tensor:
        prediction = self(x)
        loss = sorted_mse(prediction, target)
        loss = loss + smoothness_weight * self.curves.smoothness_penalty()

        # Optional, small anchor to timing; large values shrink the peaks.
        if pointwise_weight:
            loss = loss + pointwise_weight * F.mse_loss(prediction, target)
        return loss


@torch.no_grad()
def evaluate(
    model: MonotonicRangeModel, x: Tensor, y: Tensor
) -> dict[str, float]:
    """Distribution, pointwise, and peak/baseline metrics (eval mode)."""
    if len(x) == 0:
        return {}

    was_training = model.training
    model.eval()
    prediction = model(x)
    model.train(was_training)

    # Peaks should reach ~1 and baselines ~0 when the range is right.
    def quantile(t, q):
        return float(t.quantile(q, dim=0).mean())

    return {
        "sorted_mse": float(sorted_mse(prediction, y)),
        "mse": float(F.mse_loss(prediction, y)),
        "mae": float((prediction - y).abs().mean()),
        "pred_floor": quantile(prediction, 0.01),
        "pred_peak": quantile(prediction, 0.99),
        "target_floor": quantile(y, 0.01),
        "target_peak": quantile(y, 0.99),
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
    smoothness_weight: float = 1e-2,
    pointwise_weight: float = 0.0,
    progress=None,
    verbose: bool = True,
) -> list[dict[str, float]]:
    """Full-batch training with the sorted (time-invariant) loss.

    Full batches keep the sorted loss an exact comparison of the training
    distributions. Range, direction, and initial fusion weights come from
    ``data.x_train``/``data.y_train`` only. ``learning_rate`` is the peak
    OneCycleLR rate; ``progress(step, steps)`` is called after each update.
    """
    if (
        steps < 1
        or learning_rate <= 0
        or smoothness_weight < 0
        or pointwise_weight < 0
    ):
        raise ValueError("invalid training hyperparameter")
    if len(data.x_train) < 2:
        raise ValueError("training data must contain at least two samples")

    device = next(model.parameters()).device
    x_train, y_train = data.x_train.to(device), data.y_train.to(device)
    x_test, y_test = data.x_test.to(device), data.y_test.to(device)
    model.calibrate(x_train, y_train)

    optimizer = torch.optim.Adam(model.parameters(), lr=learning_rate)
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
            smoothness_weight=smoothness_weight,
            pointwise_weight=pointwise_weight,
        )
        loss.backward()
        optimizer.step()
        scheduler.step()
        if progress:
            progress(step, steps)

        if step == 0 or (step + 1) % report_every == 0:
            record = {
                "step": float(step + 1),
                "train": evaluate(model, x_train, y_train)["sorted_mse"],
            }
            test = evaluate(model, x_test, y_test)
            if test:
                record["test"] = test["sorted_mse"]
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
        steps=1000,
        learning_rate=0.05,
        smoothness_weight=1e-2,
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


def load_gesture_models(model_paths, device=None):

    # Validate device (use GPU if available)
    if not device:
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
    if isinstance(device, str):
        assert device in ('cpu', 'cuda')
        device = torch.device(device)

    loaded = [
        MonotonicRangeModel.load(path, device=device)  # model, data
        for path in model_paths]
    model_tups = [
        (model, data['cam_uid'], data['gesture']) for model, data in loaded]

    for model, _, _ in model_tups:
        model.eval()

    return model_tups


def load_latest_gesture_models(device=None):

    # Scan all models for latest camera-gesture pairs, skipping checkpoints
    # from earlier model architectures that can no longer be loaded
    latest = {}
    for path in get_gesture_model_paths():
        data = torch.load(path, weights_only=True)
        if data.get('format_version') != FORMAT_VERSION:
            logger.warning("Skipping outdated gesture model: %s", path)
            continue
        key = (data['cam_uid'], data['gesture'])
        latest[key] = path

    return load_gesture_models(list(latest.values()), device=device)


def manual_train(data_path, save=False):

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

    # Identity-map baseline: same range, direction, and initial fusion
    # weights, but untrained (identity) curves
    baseline = MonotonicRangeModel(**model.model_kwargs)
    baseline.calibrate(data.x_train, data.y_train)

    rich.print("Curve checks:", check_curves(model))
    rich.print("Fusion weights:", model.mix_weights().tolist())
    rich.print("Direction:", model.direction.tolist())
    for name, m in (("identity", baseline), ("trained", model)):
        rich.print(f"Held-out ({name}):", evaluate(m, data.x_test, data.y_test))  # noqa: E501

    # Scatter normalized input vs target (timing hysteresis shows as loops),
    # with the learned curve and the identity map overlaid
    model.eval()
    with torch.no_grad():
        u = model.oriented_inputs(data.x_test)[..., 0]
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
    plt.show()

    if save:
        out_model_path = train_on_demand(
            data_path, get_gesture_dir(), cam_uid, gesture)
        rich.print(out_model_path)


def _test():

    # Laptop
    data_path = "/home/rtaylor/Transient/20260201 - PRC - Moonshot/Data/record_1791243327340"  # PUCKER

    # Desktop
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791150789757"  # BLINK_BOTH
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791150860056"  # BLINK_LEFT
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791150926221"  # BLINK_RIGHT
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791150998256"  # BROWS_DOWN
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791151063492"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791151138554"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791151204095"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791151275392"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791151528280"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791151594815"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791151660092"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791238627085"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791238845869"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791238920095"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791238982344"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791239046663"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791239110584"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791239785029"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791239909212"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791239977663"  # 
    # data_path = "/home/rtaylor/.local/share/eyetek/gesture/record_1791240058325"  # 

    manual_train(data_path, save=False)


if __name__ == '__main__':
    _test()
