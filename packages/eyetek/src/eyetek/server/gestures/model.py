"""Instantaneous, uncertainty-weighted sensor-to-control regression."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from os import PathLike
from typing import Callable, Literal, Sequence

import numpy as np
import os
import rich
import time
import torch

from torch import Tensor, nn
from torch.nn import functional as F
from torch.optim.lr_scheduler import OneCycleLR
from torch.utils.data import DataLoader, TensorDataset

from eyetek.common import get_gesture_dir, get_gesture_model_paths
from eyetek.server.gestures.data import Gesture, get_extractor
from eyetek.server.model.torch import SaveMixin


__all__ = [
    "train_on_demand",
    "load_gesture_models",
    "load_latest_gesture_models",
    ]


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
    leakage between adjacent time samples; training batches are shuffled by
    :func:`fit`.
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

    # Reserve the chronological tail before any training-time shuffling.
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


class MonotonicSplineExperts(nn.Module):
    """C1 monotonic spline expert for each input/output channel pair.

    The default has five learned mapping values (intercept + four positive
    increments), plus an input-dependent variance for each expert. All input
    channels inform uncertainty; each spline uses only its own channel.
    """

    def __init__(
        self,
        num_inputs: int,
        num_outputs: int,
        n_knots: int = 5,
        min_slope: float = 1e-4,
    ):
        super().__init__()
        if n_knots < 3:
            raise ValueError("n_knots must be at least 3")
        self.num_inputs, self.num_outputs, self.n_knots = (
            num_inputs,
            num_outputs,
            n_knots,
        )
        self.min_slope = min_slope
        self.register_buffer("knots", torch.linspace(-3.0, 3.0, n_knots))
        init = torch.log(torch.expm1(torch.tensor(6.0 / (n_knots - 1)))).item()
        self.intercept = nn.Parameter(torch.zeros(num_inputs, num_outputs))
        self.raw_increments = nn.Parameter(
            torch.full((num_inputs, num_outputs, n_knots - 1), init)
        )

        # Normalize uncertainty features independently of spline calibration.
        # The linear bias supplies the baseline; BN needs no affine parameters.
        self.log_variance = nn.Sequential(
            nn.BatchNorm1d(num_inputs, affine=False),
            nn.Linear(num_inputs, num_inputs * num_outputs, bias=True),
        )

        # Start at the former constant variance and learn input dependence.
        nn.init.zeros_(self.log_variance[1].weight)
        nn.init.zeros_(self.log_variance[1].bias)

    def forward(
        self, x: Tensor, variance_input: Tensor | None = None
    ) -> tuple[Tensor, Tensor]:
        # Positive increments and harmonic tangents preserve monotonicity.
        increments = F.softplus(self.raw_increments) + self.min_slope
        values = torch.cat(
            (
                self.intercept.unsqueeze(-1),
                self.intercept.unsqueeze(-1) + increments.cumsum(-1),
            ),
            dim=-1,
        )
        secants = increments / (self.knots[1:] - self.knots[:-1])
        interior = (
            2
            * secants[..., :-1]
            * secants[..., 1:]
            / (secants[..., :-1] + secants[..., 1:])
        )
        tangents = torch.cat(
            (secants[..., :1], interior, secants[..., -1:]), dim=-1
        )

        # Gather the neighboring knots for each channel and output expert.
        segment = torch.bucketize(x.contiguous(), self.knots[1:-1]).clamp(
            max=self.n_knots - 2
        )
        index = segment.unsqueeze(-1).expand(-1, -1, self.num_outputs)
        value_table = values.unsqueeze(0).expand(x.shape[0], -1, -1, -1)
        tangent_table = tangents.unsqueeze(0).expand(x.shape[0], -1, -1, -1)
        y0 = value_table.gather(3, index.unsqueeze(-1)).squeeze(-1)
        y1 = value_table.gather(3, (index + 1).unsqueeze(-1)).squeeze(-1)
        m0 = tangent_table.gather(3, index.unsqueeze(-1)).squeeze(-1)
        m1 = tangent_table.gather(3, (index + 1).unsqueeze(-1)).squeeze(-1)
        left = self.knots[segment].unsqueeze(-1)
        width = (self.knots[segment + 1] - self.knots[segment]).unsqueeze(-1)

        # Hermite interpolation joins knots smoothly within the fitted range.
        t = (x.unsqueeze(-1) - left) / width
        inside = (
            (2 * t**3 - 3 * t**2 + 1) * y0
            + (t**3 - 2 * t**2 + t) * width * m0
            + (-2 * t**3 + 3 * t**2) * y1
            + (t**3 - t**2) * width * m1
        )

        # Linear tails retain endpoint slopes outside the knot range.
        below = values[..., 0].unsqueeze(0) + (
            x.unsqueeze(-1) - self.knots[0]
        ) * tangents[..., 0].unsqueeze(0)
        above = values[..., -1].unsqueeze(0) + (
            x.unsqueeze(-1) - self.knots[-1]
        ) * tangents[..., -1].unsqueeze(0)
        estimate = torch.where(
            (x < self.knots[0]).unsqueeze(-1),
            below,
            torch.where((x > self.knots[-1]).unsqueeze(-1), above, inside),
        )

        # Each expert's confidence can depend on the full sensor context.
        features = x if variance_input is None else variance_input
        log_variance = self.log_variance(features).reshape(
            x.shape[0], self.num_inputs, self.num_outputs
        )
        variance = F.softplus(log_variance) + 1e-6
        return estimate, variance


class MonotonicSqrtExperts(nn.Module):
    """Smooth square-root bend for each input/output channel pair.

    Each mapping learns an intercept and two positive limiting slopes.
    Equal slopes give an exact affine function; increasing or decreasing
    slopes give accelerating growth or diminishing sensitivity respectively.
    The bend has fixed width ``s > 0`` in normalized input units and is
    centered at zero. Larger widths give a more gradual slope transition.
    """

    def __init__(
        self,
        num_inputs: int,
        num_outputs: int,
        min_slope: float = 1e-4,
        *,
        s: float = 1.0,
    ):
        super().__init__()
        if min_slope <= 0:
            raise ValueError("min_slope must be positive")
        if not isfinite(s) or s <= 0:
            raise ValueError("s must be finite and positive")
        self.s = float(s)
        self.num_inputs = num_inputs
        self.num_outputs = num_outputs
        self.min_slope = min_slope

        # Start linear with equal, near-unit slopes. Curvature is learned
        # only when the two slopes diverge, without additional knot machinery.
        shape = (num_inputs, num_outputs)
        init = torch.log(torch.expm1(torch.tensor(1.0))).item()
        self.intercept = nn.Parameter(torch.zeros(shape))
        self.raw_left = nn.Parameter(torch.full(shape, init))
        self.raw_right = nn.Parameter(torch.full(shape, init))

        # Match the spline's uncertainty branch for controlled comparisons.
        # Raw sensor context is normalized without affine parameters; the
        # biased linear layer supplies the baseline and input dependence.
        self.log_variance = nn.Sequential(
            nn.BatchNorm1d(num_inputs, affine=False),
            nn.Linear(num_inputs, num_inputs * num_outputs, bias=True),
        )
        nn.init.zeros_(self.log_variance[1].weight)
        nn.init.zeros_(self.log_variance[1].bias)

    def forward(
        self, x: Tensor, variance_input: Tensor | None = None
    ) -> tuple[Tensor, Tensor]:
        # Positive endpoints bound the derivative everywhere, including the
        # linear tails. The sign of bend selects increasing/decreasing slope.
        left = F.softplus(self.raw_left) + self.min_slope
        right = F.softplus(self.raw_right) + self.min_slope
        mean_slope = 0.5 * (left + right)
        bend = 0.5 * (right - left)

        # Broadcast each sensor over its output experts. Subtracting s
        # anchors the bend at zero, so intercept remains the value at x=0.
        # Affine input BN handles centering and width in raw sensor units.
        inputs = x.unsqueeze(-1)
        curve = torch.sqrt(inputs.square() + self.s**2) - self.s
        estimate = self.intercept + mean_slope * inputs + bend * curve

        # Preserve the same (batch, inputs, outputs) variance contract and
        # use all raw inputs for confidence independently of mean calibration.
        features = x if variance_input is None else variance_input
        log_variance = self.log_variance(features).reshape(
            x.shape[0], self.num_inputs, self.num_outputs
        )
        variance = F.softplus(log_variance) + 1e-6
        return estimate, variance


@torch.no_grad()
def target_density_weights(
    target: Tensor,
    *,
    bins: int = 32,
    power: float = 0.5,
    max_weight: float = 10.0,
) -> Tensor:
    """Return per-target inverse-density weights with mean one per output.

    Weights are estimated only from training targets.  Each output is binned
    independently, so a common value (for example zero) receives less weight
    while sparsely observed parts of its range receive more. ``power=0.5`` is
    a conservative square-root correction; use ``power=1`` for full inverse
    frequency balancing. ``max_weight`` prevents one rare bin dominating.
    """
    if target.ndim != 2:
        raise ValueError("target must have shape (batch, num_channels_out)")
    if bins < 2 or power < 0 or max_weight < 1:
        raise ValueError(
            "bins must be >= 2, power must be non-negative, "
            "and max_weight must be >= 1"
        )
    if not torch.isfinite(target).all():
        raise ValueError("target contains NaN or infinity")

    # Balance each output separately so rare target ranges still contribute.
    weights = torch.ones_like(target)
    for channel in range(target.shape[1]):
        values = target[:, channel]
        low, high = values.min(), values.max()
        if low == high:
            continue
        edges = torch.linspace(
            low.item(),
            high.item(),
            bins + 1,
            device=target.device,
            dtype=target.dtype,
        )
        indices = torch.bucketize(values, edges[1:-1])
        counts = torch.bincount(indices, minlength=bins).to(dtype=target.dtype)

        # Laplace smoothing limits the influence of nearly empty bins.
        inverse_density = ((counts.mean() + 1) / (counts + 1)).pow(power)
        channel_weights = inverse_density[indices].clamp(max=max_weight)
        weights[:, channel] = channel_weights / channel_weights.mean()
    return weights


class MonotonicSensorModel(SaveMixin, nn.Module):
    """Input-BN, monotonic channel experts, and unbounded precision fusion.

    ``expert_type="spline"`` uses monotonic cubic splines; ``"sqrt"`` uses a
    smooth bend with two positive limiting slopes. ``n_knots`` applies only
    to splines; ``s`` sets the sqrt bend width in normalized input units.
    Both mappings have unbounded tails; clip downstream if needed.
    Input-dependent fusion weights do not guarantee a monotonic fused mean.
    """

    def __init__(
        self,
        num_channels_in: int,
        num_channels_out: int = 1,
        n_knots: int = 5,
        *,
        expert_type: Literal["spline", "sqrt"] = "sqrt",
        s: float = 1.0,
    ):
        super().__init__()
        if expert_type not in ("spline", "sqrt"):
            raise ValueError("expert_type must be 'spline' or 'sqrt'")

        # Save constructor settings with weights so inference reconstructs
        # the same mapping, including hyperparameters absent from state_dict.
        self.model_kwargs = {
            "num_channels_in": num_channels_in,
            "num_channels_out": num_channels_out,
            "n_knots": n_knots,
            "expert_type": expert_type,
            "s": s,
        }

        # Affine BN calibrates location and width in each expert's domain.
        # This calibration is shared across outputs for each sensor; negative
        # BN gains can reverse monotonic direction relative to raw inputs.
        # The variance branch separately normalizes raw inputs without affine.
        self.input_norm = nn.BatchNorm1d(num_channels_in, affine=True)
        if expert_type == "spline":
            self.experts = MonotonicSplineExperts(
                num_channels_in, num_channels_out, n_knots
            )
        else:
            self.experts = MonotonicSqrtExperts(
                num_channels_in, num_channels_out, s=s
            )
        self.scale = nn.Parameter(
            torch.ones(num_channels_in, num_channels_out)
        )
        self.bias = nn.Parameter(torch.zeros(num_channels_out))

    def save(self, model_path, save_json=False, **data):
        """Save weights, constructor settings, and a checkpoint version."""
        data["format_version"] = 1
        super().save(model_path, save_json=save_json, **data)

    def forward(self, x: Tensor, *, return_details=False, clamp_mean=False):
        if x.ndim != 2 or x.shape[1] != self.input_norm.num_features:
            raise ValueError(
                f"x must have shape (batch, {self.input_norm.num_features})"
            )
        # Both tensors have shape (batch, input channels, output channels).
        # Each estimate uses one sensor; its variance uses all sensor inputs
        # to express context-dependent uncertainty before the scale gate.
        estimates, expert_variance = self.experts(
            self.input_norm(x), variance_input=x
        )

        # Scale is a learned, sample-independent gain per input/output pair.
        # It changes the estimate's magnitude and can reverse its sign.
        # Variance instead adjusts confidence without rescaling the estimate:
        # larger variance reduces relevance; smaller variance increases it.
        scaled = estimates * self.scale.unsqueeze(0)

        # Scale also gates confidence: larger |scale| increases precision.
        # Squaring makes this gate nonnegative even for negative gains, and
        # gives either sign the same confidence at equal magnitude. At zero,
        # both the estimate and precision vanish, enabling L1 sensor pruning.
        # This is a modeling choice, not ordinary variance propagation:
        # Var(scale * X) = scale**2 * Var(X) would instead reduce precision
        # as |scale| grows. Here the effective variance is variance/scale**2
        # for nonzero scale, so scale couples signal gain and relevance.
        precision = self.scale.square().unsqueeze(0) / expert_variance

        # Sum precision over sensors to obtain the fused confidence for each
        # output. Its reciprocal is the latent variance; the floor prevents
        # division by zero when every sensor is gated off.
        latent_variance = 1.0 / precision.sum(dim=1).clamp_min(1e-6)

        # Multiplying by latent_variance normalizes the precision weights
        # (above the floor). Bias adds a shared output offset after fusion.
        # Under fused NLL, expert variances are learned fusion parameters;
        # they need not equal each expert's standalone prediction error.
        latent_mean = (precision * scaled).sum(
            dim=1
        ) * latent_variance + self.bias

        if clamp_mean:
            latent_mean = torch.clamp(latent_mean, 0, 1)

        if return_details:
            return (
                latent_mean,
                latent_variance,
                {
                    "expert_estimates": estimates,
                    "expert_variance": expert_variance,
                    "precision": precision,
                },
            )
        return latent_mean, latent_variance

    def nll_loss(
        self, x: Tensor, target: Tensor, weights: Tensor | None = None
    ) -> Tensor:
        prediction, variance = self(x)
        nll = 0.5 * (
            torch.log(variance) + (target - prediction).square() / variance
        )
        if weights is None:
            return nll.mean()
        if weights.shape != nll.shape:
            raise ValueError(f"weights must have shape {tuple(nll.shape)}")
        return (nll * weights).sum() / weights.sum().clamp_min(1e-12)


@torch.no_grad()
def evaluate(
    model: MonotonicSensorModel, x: Tensor, y: Tensor
) -> dict[str, float]:
    if len(x) == 0:
        return {}

    # Use running statistics for comparable full-dataset evaluation.
    was_training = model.training
    model.eval()
    prediction, variance = model(x)
    result = {
        "nll": float(
            (
                0.5
                * (torch.log(variance) + (y - prediction).square() / variance)
            ).mean()
        ),
        "mse": float(F.mse_loss(prediction, y)),
        "mae": float((prediction - y).abs().mean()),
    }
    model.train(was_training)
    return result


def fit(
    model: MonotonicSensorModel,
    data: DataSplit,
    *,
    epochs: int = 300,
    batch_size: int = 256,
    learning_rate: float = 0.05,
    l1_scale: float = 0.0,
    target_balance_power: float | None = 0.5,
    target_balance_bins: int = 32,
    target_balance_max_weight: float = 10.0,
    progress=None,
    verbose: bool = True,
) -> list[dict[str, float]]:
    """Train with NLL and optional inverse-target-density balancing.

    Set ``target_balance_power=None`` or ``0`` to use ordinary, unweighted
    NLL. The balancing weights are calculated once from ``data.y_train`` and
    never from test targets. ``learning_rate`` is the peak OneCycleLR rate;
    the scheduler advances after each optimizer update. Full batches require
    ``batch_size >= 2`` and at least ``batch_size`` training samples.
    """
    if epochs < 1 or batch_size < 2 or learning_rate <= 0 or l1_scale < 0:
        raise ValueError("invalid training hyperparameter")
    if len(data.x_train) < batch_size:
        raise ValueError("training data must contain at least one full batch")

    # Compute balancing weights once using only the training split.
    device = next(model.parameters()).device
    x_train, y_train = data.x_train.to(device), data.y_train.to(device)
    if target_balance_power is None:
        train_weights = torch.ones_like(y_train)
    else:
        train_weights = target_density_weights(
            y_train,
            bins=target_balance_bins,
            power=target_balance_power,
            max_weight=target_balance_max_weight,
        )
    loader = DataLoader(
        TensorDataset(x_train, y_train, train_weights),
        batch_size=batch_size,
        shuffle=True,
        drop_last=True,
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)
    scheduler = OneCycleLR(
        optimizer,
        max_lr=learning_rate,
        epochs=epochs,
        steps_per_epoch=len(loader),
    )

    history = []
    for epoch in range(epochs):
        model.train()
        for x_batch, y_batch, weight_batch in loader:
            optimizer.zero_grad(set_to_none=True)

            # Fit uncertainty-weighted predictions; optionally prune sensors.
            loss = model.nll_loss(x_batch, y_batch, weight_batch)
            loss = loss + l1_scale * model.scale.abs().mean()
            loss.backward()
            optimizer.step()
            scheduler.step()

        # Report unweighted NLL so epoch metrics remain comparable.
        record = {
            "epoch": float(epoch + 1),
            "train": evaluate(model, x_train, y_train)["nll"],
        }
        test = evaluate(model, data.x_test.to(device), data.y_test.to(device))
        if test:
            record["test"] = test["nll"]
        history.append(record)
        if progress:
            progress(epoch, epochs)
        if verbose and (epoch == 0 or (epoch + 1) % max(1, epochs // 10) == 0):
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
    model = MonotonicSensorModel(
        num_channels_in=x.shape[1],
        num_channels_out=y.shape[1],
        )
    fit(
        model,
        data,
        epochs=300,
        batch_size=256,
        learning_rate=0.05,
        l1_scale=0.1,
        target_balance_power=0.5,
        target_balance_bins=32,
        target_balance_max_weight=10.0,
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
        MonotonicSensorModel.load(path, device=device)  # model, data
        for path in model_paths]
    model_tups = [
        (model, data['cam_uid'], data['gesture']) for model, data in loaded]

    for model, _, _ in model_tups:
        model.eval()

    return model_tups


def load_latest_gesture_models(device=None):

    # Scan all models for latest camera-gesture pairs
    latest = {}
    for path in get_gesture_model_paths():
        data = torch.load(path, weights_only=True)
        key = (data['cam_uid'], data['gesture'])
        latest[key] = path

    return load_gesture_models(list(latest.values()), device=device)


def _test_sqrt(x, raw_left, raw_right, intercept):

    s = 1.0
    min_slope = 1e-4

    from scipy.special import softplus

    left = softplus(raw_left) + min_slope
    right = softplus(raw_right) + min_slope
    mean_slope = 0.5 * (left + right)
    bend = 0.5 * (right - left)

    print(left, right, mean_slope, bend)

    curve = np.sqrt(x**2 + s**2) - s
    estimate = intercept + mean_slope * x + bend * curve

    return estimate


def _test():

    # import matplotlib.pyplot as plt
    # x = np.linspace(-2, 2, 1000)
    # for l in np.linspace(-10, 10, 3):
    #     for r in np.linspace(-10, 10, 3):
    #         y = _test_sqrt(x, l, r, 0)
    #         plt.plot(x, y)
    # plt.show()
    # return

    data_paths = [
        # "/home/rtaylor/Workspace/eyetek/sandbox/notes/record_1790100287882",  # right
        # "/home/rtaylor/Workspace/eyetek/sandbox/notes/record_1790973550530",  # left
        "/home/rtaylor/Workspace/eyetek/sandbox/notes/record_1790973730399",  # both
        ]

    cam_uid = "a6dc3f27e6072bad"

    out_model_path = get_gesture_dir()

    # out_model_path = train_on_demand(data_paths, out_model_path, cam_uid, 'SHOULDER_UP_RIGHT')
    # out_model_path = train_on_demand(data_paths, out_model_path, cam_uid, 'SHOULDER_UP_LEFT')
    out_model_path = train_on_demand(data_paths, out_model_path, cam_uid, 'SHOULDER_UP_BOTH')

    rich.print(out_model_path)


if __name__ == '__main__':
    _test()
