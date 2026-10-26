"""Training a camera's gesture model from its calibration recordings.

Each recording shows one gesture, so it labels only that gesture's group: the
gesture's target activation ``t``, with every sibling in the group at 0.
Sibling recordings are therefore each other's negatives (e.g. BLINK_BOTH
frames teach BLINK_LEFT what it is not). Other groups take nothing from it;
e.g. natural blinks during a shoulder recording are not labeled at all.

Targets are sharp pulses while the human imitation is a wider, time-shifted
plateau. Pointwise losses learn ``E[y|x]`` and therefore shrink the peak, so
a robust range term (see :func:`range_loss`) pulls the lowest and highest
tails of a gesture's output on its own recording out to 0 and 1. Per
trained gesture, a group's loss combines:

1. Its softmax probability: pointwise MSE plus the range term on its own
   recording, and the mean square on its siblings' recordings (negatives).
2. Its evidence: pointwise MSE plus the range term on its own recording
   only, which keeps the monotone curves calibrated as single-gesture
   detectors (the former per-gesture objective).
3. A smoothness penalty on the monotone curves.

Training data is augmented with random per-recording amplitude changes (see
:class:`Augmentation`).
"""

from __future__ import annotations

import logging
import numpy as np
import os
import rich
import time
import torch

from dataclasses import dataclass, field
from os import PathLike

from torch import Tensor
from torch.nn import functional as F
from torch.optim.lr_scheduler import OneCycleLR

from eyetek.common import get_gesture_dir

from .data import (
    GestureRecording,
    find_gesture_recordings,
    get_group_extractor,
    load_gesture_recording,
    resolve_cam_uid,
)
from .model import GestureModel, default_model_path
from .types import GESTURE_GROUPS, as_gesture, get_gesture_group


logger = logging.getLogger(__name__)


__all__ = [
    "Augmentation",
    "train_camera_model",
    "train_on_demand",
]


@dataclass
class GroupData:
    """One group's training rows, channel-last tensors."""

    x: Tensor  # (N, C) signals
    y: Tensor  # (N, 1 + K) soft labels: none, then each gesture
    weight: Tensor  # (N,) each recording's rows sum to N / recordings
    rec: Tensor  # (N,) recording index of each row
    rec_gesture: Tensor  # (R,) gesture index (within the group) of each
    names: list[str] = field(default_factory=list)  # recording names

    def gesture_rows(self, k: int) -> Tensor:
        """Mask of the rows from gesture ``k``'s recordings."""
        return self.rec_gesture[self.rec] == k

    def gesture_index(self, k: int) -> tuple[Tensor, Tensor, Tensor]:
        """Indices of the rows from gesture ``k``'s recordings, of the
        others, and the others' weights normalized to sum to 1 (cached)."""
        cache = self.__dict__.setdefault("_index_cache", {})
        if k not in cache:
            own = self.gesture_rows(k)
            others = (~own).nonzero()[:, 0]
            weight = self.weight[others]
            weight = weight / weight.sum().clamp_min(1e-12)
            cache[k] = (own.nonzero()[:, 0], others, weight)
        return cache[k]

    def to(self, device):
        return GroupData(
            self.x.to(device),
            self.y.to(device),
            self.weight.to(device),
            self.rec.to(device),
            self.rec_gesture.to(device),
            self.names,
        )


def build_group_data(
    group,
    recordings: list[GestureRecording],
    dtype=torch.float32,
) -> GroupData:
    """Stack a group's recordings into labeled training rows."""
    group = get_gesture_group(group)
    num_gestures = len(group.gestures)
    if not recordings:
        raise ValueError(f"No recordings for group {group.name}")

    xs, ys, weights, recs, rec_gesture = [], [], [], [], []
    for r, rec in enumerate(recordings):
        if rec.group != group:
            raise ValueError(f"{rec.name} is not a {group.name} recording")
        k = group.gestures.index(rec.gesture)
        n = len(rec)
        t = torch.as_tensor(rec.target, dtype=dtype)
        y = torch.zeros(n, 1 + num_gestures, dtype=dtype)
        y[:, 0] = 1 - t
        y[:, 1 + k] = t
        xs.append(torch.as_tensor(rec.signals, dtype=dtype))
        ys.append(y)
        weights.append(torch.full((n,), 1 / n, dtype=dtype))
        recs.append(torch.full((n,), r, dtype=torch.long))
        rec_gesture.append(k)

    weight = torch.cat(weights)
    weight *= len(weight) / len(recordings)  # mean of 1
    return GroupData(
        x=torch.cat(xs),
        y=torch.cat(ys),
        weight=weight,
        rec=torch.cat(recs),
        rec_gesture=torch.tensor(rec_gesture, dtype=torch.long),
        names=[rec.name for rec in recordings],
    )


def build_training_data(recordings) -> dict[str, GroupData]:
    """Group recordings by gesture group; groups without any are left out."""
    by_group = {}
    for rec in recordings:
        by_group.setdefault(rec.group.name, []).append(rec)
    return {
        group.name: build_group_data(group, by_group[group.name])
        for group in GESTURE_GROUPS
        if group.name in by_group
    }


def new_camera_model(cam_uid=None, bins=32) -> GestureModel:
    """An untrained model with every group (channel counts from the group
    extractors)."""
    groups = {
        group.name: _num_channels(group, cam_uid) for group in GESTURE_GROUPS
    }
    return GestureModel(groups, bins=bins)


def _num_channels(group, cam_uid):
    """Number of channels the group extractor produces (via a dummy frame)."""
    extractor = get_group_extractor(group, cam_uid)
    dummy = dict(
        face_ts=np.zeros(1),
        face_blendshapes=np.zeros((1, 52), np.float32),
        face_transforms=np.eye(4, dtype=np.float32)[None],
        pose_ts=np.zeros(1),
        pose_landmarks=np.zeros((1, 33, 3), np.float32),
    )
    return extractor.extract_from_cam_data(dummy)[1].shape[1]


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


def fit_loss(
    prediction: Tensor,
    target: Tensor,
    range_weight: float = 5.0,
    tail_fraction: float = 0.05,
) -> Tensor:
    """Pointwise MSE plus the range term, over one gesture's own rows."""
    loss = F.mse_loss(prediction, target)
    return loss + range_weight * range_loss(prediction, tail_fraction)


def group_loss(
    head,
    data: GroupData,
    x: Tensor,
    *,
    range_weight: float = 5.0,
    tail_fraction: float = 0.05,
    evidence_weight: float = 1.0,
    probability_weight: float = 1.0,
    smoothness_weight: float = 1e-2,
) -> Tensor:
    """Loss of one group head (see the module docstring)."""
    evidence = head.evidence(x)
    fit_kwargs = dict(range_weight=range_weight, tail_fraction=tail_fraction)
    if probability_weight:
        probs = F.softmax(head.logits(evidence), dim=1)

    terms = []
    for k in head.trained.nonzero()[:, 0].tolist():
        own, others, others_weight = data.gesture_index(k)
        t = data.y[own, 1 + k]

        # Evidence: fit on its own recording only. The monotone evidence
        # can't always tell siblings apart by itself (during a wink, both
        # eyes' blendshapes rise), so negatives are left to the softmax.
        term = evidence_weight * fit_loss(evidence[own, k], t, **fit_kwargs)

        # Probability: fit on its own recording, zero on siblings'
        if probability_weight:
            p = probs[:, 1 + k]
            prob_term = fit_loss(p[own], t, **fit_kwargs)
            if len(others):
                negatives = (others_weight * p[others].square()).sum()
                prob_term = prob_term + negatives
            term = term + probability_weight * prob_term
        terms.append(term)
    loss = torch.stack(terms).mean()

    loss = loss + smoothness_weight * head.curves.smoothness_penalty()
    return loss


@dataclass(frozen=True)
class Augmentation:
    """Random per-recording amplitude changes, redrawn every training step.

    Mimics session-to-session variation (posture, lighting, landmark bias)
    so the model can't key on one recording's quirks. Scales are fractions
    of each channel's spread (its standard deviation over the group's rows).
    """

    offset: float = 0.2  # baseline shift, per recording and channel
    gain: float = 0.1  # log-scale gain about the recording's median
    noise: float = 0.02  # independent noise per sample


class _Augmenter:
    def __init__(self, data: GroupData, aug: Augmentation, generator):
        self._data = data
        self._aug = aug
        self._gen = generator
        self._spread = data.x.std(0).clamp_min(1e-8)
        self._center = torch.stack(
            [
                data.x[data.rec == r].median(0).values
                for r in range(len(data.rec_gesture))
            ]
        )

    def __call__(self) -> Tensor:
        data, aug, gen = self._data, self._aug, self._gen
        num_recs, num_channels = self._center.shape

        def randn(*shape):
            return torch.randn(*shape, generator=gen).to(data.x.device)

        offset = randn(num_recs, num_channels) * aug.offset * self._spread
        gain = torch.exp(randn(num_recs, num_channels) * aug.gain)
        noise = randn(*data.x.shape) * aug.noise * self._spread
        center = self._center[data.rec]
        x = center + (data.x - center) * gain[data.rec] + offset[data.rec]
        return x + noise


def fit(
    model: GestureModel,
    groups: dict[str, GroupData],
    *,
    steps: int = 1000,
    learning_rate: float = 0.05,
    evidence_weight: float = 1.0,
    range_weight: float = 5.0,
    tail_fraction: float = 0.05,
    smoothness_weight: float = 1e-2,
    warmup: float = 0.3,
    augmentation: Augmentation | None = Augmentation(),
    seed: int = 0,
    progress=None,
    verbose: bool = True,
) -> list[dict[str, float]]:
    """Full-batch training of every group in ``groups`` at once.

    Marks the gestures with recordings as trained (the rest stay masked).
    For the first ``warmup`` fraction of steps only the evidence is trained
    (on each gesture's own recording), so that each channel's direction is
    set by the gesture itself before its siblings' negatives join in.
    Full batches make the tail means and BN statistics exact for the training
    set. ``learning_rate`` is the peak OneCycleLR rate; ``progress(step,
    steps)`` is called after each update.
    """
    if (
        steps < 1
        or learning_rate <= 0
        or evidence_weight < 0
        or range_weight < 0
        or not 0 < tail_fraction < 0.5
        or smoothness_weight < 0
        or not 0 <= warmup < 1
    ):
        raise ValueError("invalid training hyperparameter")
    if not groups:
        raise ValueError("no training data")

    device = next(model.parameters()).device
    groups = {name: data.to(device) for name, data in groups.items()}
    for name, head in model.heads.items():
        head.trained.zero_()
        if name not in groups:
            continue
        data = groups[name]
        for k in data.rec_gesture.unique().tolist():
            own, _, _ = data.gesture_index(k)
            if len(own) < 2:
                raise ValueError(f"{name}: at least two samples required")
            head.trained[k] = True
            head.set_input_stats(k, data.x[own])

    generator = torch.Generator().manual_seed(seed)
    augmenters = (
        {
            name: _Augmenter(data, augmentation, generator)
            for name, data in groups.items()
        }
        if augmentation
        else {}
    )

    params = [
        p
        for name in groups
        for p in model.heads[name].parameters()
        if p.requires_grad
    ]
    optimizer = torch.optim.Adam(params, lr=learning_rate, foreach=True)
    scheduler = OneCycleLR(optimizer, max_lr=learning_rate, total_steps=steps)
    loss_kwargs = dict(
        evidence_weight=evidence_weight,
        range_weight=range_weight,
        tail_fraction=tail_fraction,
        smoothness_weight=smoothness_weight,
    )

    # The model's tensors are small, so training is bound by per-op
    # overhead, which intra-op threading only adds to
    prev_threads = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        return _fit_loop(
            model,
            groups,
            optimizer,
            scheduler,
            augmenters,
            loss_kwargs,
            steps,
            warmup,
            progress,
            verbose,
        )
    finally:
        torch.set_num_threads(prev_threads)


def _fit_loop(
    model,
    groups,
    optimizer,
    scheduler,
    augmenters,
    loss_kwargs,
    steps,
    warmup,
    progress,
    verbose,
):
    history = []
    report_every = max(1, steps // 10)
    warmup_steps = int(warmup * steps)
    for step in range(steps):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        loss = 0
        for name, data in groups.items():
            x = augmenters[name]() if augmenters else data.x
            loss = loss + group_loss(
                model.heads[name],
                data,
                x,
                probability_weight=float(step >= warmup_steps),
                **loss_kwargs,
            )
        loss.backward()
        optimizer.step()
        scheduler.step()
        if progress:
            progress(step, steps)

        if step == 0 or (step + 1) % report_every == 0:
            record = {"step": step + 1, "loss": float(loss.detach())}
            metrics = evaluate(model, groups)
            for g, m in metrics["gestures"].items():
                record[g] = round(m["hit_rate"] - m["false_rate"], 3)
            history.append(record)
            if verbose:
                print(record)
    return history


@torch.no_grad()
def evaluate(model: GestureModel, groups: dict[str, GroupData]) -> dict:
    """Frame-level metrics on clean data (eval mode).

    A row's true label is the gesture whose target is at least 0.5, else
    none; its prediction is the most probable of none and the gestures.

    - groups[name]: ``labels`` and the row-normalized ``confusion`` matrix
      (true label by row, prediction by column), weighted by recording
    - gestures[name]: ``hit_rate`` (true gesture rows predicted as it),
      ``false_rate`` (other rows predicted as it) and ``peak`` (mean of its
      top 5% probabilities in its own recordings)
    """
    was_training = model.training
    model.eval()
    result = {"groups": {}, "gestures": {}}
    for name, data in groups.items():
        group = model.groups[name]
        probs = model.heads[name](data.x)
        active = data.y[:, 1:] >= 0.5
        true = torch.where(active.any(1), active.float().argmax(1) + 1, 0)
        pred = probs.argmax(1)

        size = 1 + len(group.gestures)
        confusion = torch.zeros(size, size, device=data.x.device)
        confusion.index_put_((true, pred), data.weight, accumulate=True)
        confusion /= confusion.sum(1, keepdim=True).clamp_min(1e-12)
        result["groups"][name] = {
            "labels": ["NONE"] + [g.name for g in group.gestures],
            "confusion": confusion.tolist(),
        }

        for k in model.heads[name].trained.nonzero()[:, 0].tolist():
            is_true = true == 1 + k
            is_pred = pred == 1 + k
            own = data.gesture_rows(k)
            _, peak = tail_means(probs[own, 1 + k], 0.05)
            result["gestures"][group.gestures[k].name] = {
                "hit_rate": _weighted_mean(is_pred, is_true, data.weight),
                "false_rate": _weighted_mean(is_pred, ~is_true, data.weight),
                "peak": float(peak),
            }
    model.train(was_training)
    return result


def _weighted_mean(values, rows, weight):
    w = weight[rows]
    if w.sum() == 0:
        return float("nan")
    return float((values[rows].float() * w).sum() / w.sum())


def load_recordings(cam_uid, paths, required=()):
    """Load ``{gesture: path}`` recordings for a camera.

    Recordings of gestures in ``required`` must load; others that fail are
    skipped with a warning (that gesture stays untrained).
    """
    recordings = []
    for gesture, path in paths.items():
        try:
            rec = load_gesture_recording(
                path, cam_uid=cam_uid, gesture=gesture
            )
        except Exception as e:
            if gesture in required:
                raise
            logger.warning(
                "Skipping %s recording %s: %s", gesture.name, path, e
            )
            continue
        recordings.append(rec)
    return recordings


def train_camera_model(
    cam_uid,
    recordings=None,
    out_path=None,
    gesture_dir=None,
    progress=None,
    verbose=True,
    **fit_kwargs,
):
    """Train and save a camera's gesture model; returns the model's path.

    Uses the newest recording of each gesture for the camera in
    ``gesture_dir`` (by default the app's gesture directory). ``recordings``
    (``{gesture: path}``) adds or replaces entries; these must load, while
    others that fail are skipped with a warning. ``out_path`` is a file, or a
    directory for an auto-named file (default: ``gesture_dir``).
    """
    gesture_dir = os.path.expanduser(gesture_dir or get_gesture_dir())
    paths = find_gesture_recordings(cam_uid, gesture_dir)
    required = {
        as_gesture(g): os.path.expanduser(os.fspath(p))
        for g, p in (recordings or {}).items()
    }
    paths.update(required)

    recs = load_recordings(cam_uid, paths, required)
    if not recs:
        raise ValueError(f"No gesture recordings for camera {cam_uid}")
    groups = build_training_data(recs)

    model = new_camera_model(cam_uid)
    fit(model, groups, progress=progress, verbose=verbose, **fit_kwargs)
    metrics = evaluate(model, groups)
    if verbose:
        print_metrics(metrics)

    now = time.time()
    out_path = default_model_path(out_path or gesture_dir, cam_uid, now)
    model.save(
        out_path,
        cam_uid=cam_uid,
        time_ms=int(now * 1000),
        recordings={rec.gesture.name: rec.path for rec in recs},
        metrics=metrics,
    )
    logger.info("Saved gesture model: %s", out_path)
    return out_path


def train_on_demand(
    data_paths,
    out_model_path,
    cam_uid,
    gesture,
    progress=None,
    verbose=True,
):
    """Retrain a camera's gesture model after recording one gesture.

    Kept for callers of the former per-gesture training. ``data_paths`` is
    the new recording; the camera's other gestures use the newest recordings
    in the same directory. Returns the path of the camera's model.
    """
    paths = (
        [data_paths]
        if isinstance(data_paths, (str, PathLike))
        else list(data_paths)
    )
    if len(paths) != 1:
        raise ValueError("Exactly one recording expected")
    path = os.path.normpath(os.path.expanduser(os.fspath(paths[0])))
    return train_camera_model(
        cam_uid,
        recordings={gesture: path},
        out_path=out_model_path,
        gesture_dir=os.path.dirname(path),
        progress=progress,
        verbose=verbose,
    )


def print_metrics(metrics):
    for name, m in metrics["gestures"].items():
        rich.print(
            f"{name:>18}: hit {m['hit_rate']:.3f}  "
            f"false {m['false_rate']:.4f}  peak {m['peak']:.3f}"
        )


def main():
    """Retrain a camera's gesture model from its existing recordings.

    E.g. after upgrading from the per-gesture models:

        python -m eyetek.gestures.train CAMERA_UID [--gesture-dir DIR]
    """
    import argparse

    parser = argparse.ArgumentParser(description=main.__doc__.split("\n")[0])
    parser.add_argument("camera", help="camera UID or prefix")
    parser.add_argument(
        "--gesture-dir",
        default=None,
        help="folder of recordings and models (default: the app's)",
    )
    parser.add_argument("--out", default=None, help="model file or folder")
    args = parser.parse_args()

    gesture_dir = os.path.expanduser(args.gesture_dir or get_gesture_dir())
    cam_uid = resolve_cam_uid(args.camera, gesture_dir)
    path = train_camera_model(
        cam_uid, out_path=args.out, gesture_dir=gesture_dir, verbose=False
    )
    data = torch.load(path, map_location="cpu", weights_only=True)
    print_metrics(data["metrics"])
    rich.print(f"Saved gesture model: {path}")


if __name__ == "__main__":
    main()
