"""Event-level evaluation of a camera's gesture model on held-out data.

The last ``test_ratio`` of each recording's repetitions is held out and the
model is trained on the rest. Held-out data then runs through the live path
(raw signals, the model, RawGestureAggregator) and activations are counted
per recording:

- hits: repetitions during which the recorded gesture activated
- extra: activations of the recorded gesture between repetitions
- false: activations of any other gesture (combined gestures that include
  the recorded one, e.g. BLINK_EITHER for BLINK_LEFT, don't count)

Usage::

    python -m eyetek.gestures.evaluate CAMERA_UID [--gesture-dir DIR]
        [--test-ratio 0.3] [--steps 1000] [--plot OUT.png]

``CAMERA_UID`` may be a prefix (e.g. the 6 characters in file names).
"""

from __future__ import annotations

import argparse
import logging
import numpy as np
import os
import rich
import torch

from dataclasses import dataclass

from eyetek.common import get_gesture_dir
from ..messages import RawGesture
from .data import (
    GestureRecording,
    find_gesture_recordings,
    get_group_extractor,
    resolve_cam_uid,
)
from .model import GestureModel
from .processor import RawGestureAggregator
from .train import (
    build_training_data,
    evaluate,
    fit,
    load_recordings,
    new_camera_model,
    print_metrics,
)
from .types import COMBINED_GESTURES, GestureState


logger = logging.getLogger(__name__)


__all__ = [
    "HeldOut",
    "count_activations",
    "cross_validate",
    "evaluate_events",
    "model_predictor",
    "split_recording",
]


@dataclass
class HeldOut:
    """The held-out tail of a recording: its time span (camera clock, ms)
    and the spans of its repetitions."""

    name: str
    gesture: object
    cam_data: dict
    start_ms: float
    stop_ms: float
    reps: list


def split_recording(rec: GestureRecording, test_ratio: float):
    """Split a recording between repetitions: (training part, HeldOut).

    The split falls in the pause nearest to the last ``test_ratio`` of the
    recording's repetitions.
    """
    reps = rec.reps()
    if len(reps) < 2:
        raise ValueError(f"{rec.name}: too few repetitions to split")
    num_test = min(len(reps) - 1, max(1, int(round(test_ratio * len(reps)))))
    first = len(reps) - num_test
    split = (reps[first - 1][1] + reps[first][0]) // 2

    ts = rec.ts
    held_out = HeldOut(
        name=rec.name,
        gesture=rec.gesture,
        cam_data=rec.cam_data,
        start_ms=float(ts[split]),
        stop_ms=float(ts[-1]),
        reps=[(float(ts[a]), float(ts[b - 1])) for a, b in reps[first:]],
    )
    return rec.take(slice(0, split)), held_out


def model_predictor(model: GestureModel, cam_uid):
    """``predict(cam_data) -> {gesture: (ts, probs)}`` for every output
    gesture, run on raw recorded streams as live inference would."""

    @torch.no_grad()
    def predict(cam_data):
        model.eval()
        device = next(model.parameters()).device
        out = {}
        for group in model.trained_groups():
            extractor = get_group_extractor(group, cam_uid)
            ts, signals = extractor.extract_from_cam_data(cam_data)
            x = torch.from_numpy(signals).to(device)
            for gesture, probs in model.gesture_probs(group, x).items():
                out[gesture] = (ts, probs.cpu().numpy())
        return out

    return predict


def count_activations(gesture, ts, probs, start_ms, stop_ms):
    """Activation times (ms) of a gesture's live signal within a time span,
    discretized by RawGestureAggregator as at runtime."""
    agg = RawGestureAggregator()
    active = GestureState.ACTIVE.value
    onsets = []
    keep = (ts >= start_ms) & (ts <= stop_ms)
    for t, p in zip(ts[keep], probs[keep]):
        msg = agg(
            RawGesture(
                camera="00",
                timestamp=int(t),
                type=gesture.value,
                signal=float(p),
                variance=0.0,
            )
        )
        if msg is not None and msg.state == active:
            onsets.append(float(t))
    return onsets


def _includes(output, gesture):
    return output == gesture or gesture in COMBINED_GESTURES.get(output, ())


def evaluate_events(predict, held_out, margin_ms=500):
    """Count activations in each held-out recording (see module docstring).

    Returns one row per recording: ``{name, gesture, reps, hits, extra,
    false: {gesture name: count}}``.
    """
    rows = []
    for h in held_out:
        windows = [(a - margin_ms, b + margin_ms) for a, b in h.reps]
        hits, extra, false = set(), 0, {}
        for output, (ts, probs) in predict(h.cam_data).items():
            onsets = count_activations(
                output, ts, probs, h.start_ms, h.stop_ms
            )
            if not _includes(output, h.gesture):
                if onsets:
                    false[output.name] = len(onsets)
                continue
            if output != h.gesture:
                continue
            for t in onsets:
                inside = [i for i, (a, b) in enumerate(windows) if a <= t <= b]
                if inside:
                    hits.update(inside)
                else:
                    extra += 1
        rows.append(
            dict(
                name=h.name,
                gesture=h.gesture.name,
                reps=len(h.reps),
                hits=len(hits),
                extra=extra,
                false=dict(sorted(false.items(), key=lambda kv: -kv[1])),
            )
        )
    return rows


def print_event_report(rows, title="Held-out activations"):
    from rich.table import Table

    table = Table(title=title)
    for col in ("gesture", "hits", "extra", "false", "false activations"):
        table.add_column(col, justify="left" if col[0] in "gf" else "right")
    totals = dict(reps=0, hits=0, extra=0, false=0)
    for r in rows:
        num_false = sum(r["false"].values())
        detail = ", ".join(f"{k} x{v}" for k, v in r["false"].items())
        table.add_row(
            r["gesture"],
            f"{r['hits']}/{r['reps']}",
            str(r["extra"]),
            str(num_false),
            detail,
        )
        totals["reps"] += r["reps"]
        totals["hits"] += r["hits"]
        totals["extra"] += r["extra"]
        totals["false"] += num_false
    table.add_row(
        "TOTAL",
        f"{totals['hits']}/{totals['reps']}",
        str(totals["extra"]),
        str(totals["false"]),
        "",
        style="bold",
    )
    rich.print(table)
    return totals


def load_split_recordings(cam_uid, gesture_dir=None, test_ratio=0.3):
    """Newest recording of each gesture, split: (training parts, held out)."""
    paths = find_gesture_recordings(cam_uid, gesture_dir)
    train, held_out = [], []
    for rec in load_recordings(cam_uid, paths):
        part, h = split_recording(rec, test_ratio)
        train.append(part)
        held_out.append(h)
    return train, held_out


def cross_validate(
    cam_uid,
    gesture_dir=None,
    test_ratio=0.3,
    verbose=True,
    **fit_kwargs,
):
    """Train on each recording's head; evaluate events on the held-out tails.

    Returns ``(model, frame_metrics, event_rows, held_out)``.
    """
    train, held_out = load_split_recordings(cam_uid, gesture_dir, test_ratio)
    groups = build_training_data(train)
    model = new_camera_model(cam_uid)
    fit(model, groups, verbose=False, **fit_kwargs)
    metrics = evaluate(model, groups)
    rows = evaluate_events(model_predictor(model, cam_uid), held_out)
    if verbose:
        rich.print("[bold]Training data (frame level)[/bold]")
        print_metrics(metrics)
        print_event_report(rows)
    return model, metrics, rows, held_out


def plot_held_out(predict, held_out, out_path):
    """Plot each held-out tail: repetitions and the probabilities of the
    gestures in the recorded gesture's group."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(
        len(held_out), 1, figsize=(14, 2.2 * len(held_out)), squeeze=False
    )
    for ax, h in zip(axes[:, 0], held_out):
        for a, b in h.reps:
            ax.axvspan(
                (a - h.start_ms) / 1000, (b - h.start_ms) / 1000, color="0.85"
            )
        for output, (ts, probs) in predict(h.cam_data).items():
            if output.name.split("_")[0] != h.gesture.name.split("_")[0]:
                continue  # same family only (e.g. BLINK_*), for legibility
            keep = (ts >= h.start_ms) & (ts <= h.stop_ms)
            ax.plot(
                (ts[keep] - h.start_ms) / 1000,
                probs[keep],
                lw=1.5 if output == h.gesture else 0.8,
                label=output.name,
            )
        ax.axhline(0.5, color="k", lw=0.5, ls=":")
        ax.set_ylim(-0.05, 1.05)
        ax.set_title(f"{h.gesture.name} ({h.name})", fontsize=9)
        ax.legend(loc="upper right", fontsize=7)
    axes[-1, 0].set_xlabel("time (s)")
    fig.tight_layout()
    fig.savefig(out_path, dpi=80)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("camera", help="camera UID or prefix")
    parser.add_argument(
        "--gesture-dir",
        default=None,
        help="folder of recordings and models (default: the app's)",
    )
    parser.add_argument(
        "--test-ratio",
        type=float,
        default=0.3,
        help="share of each recording held out for testing (default: 0.3)",
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=1000,
        help="training steps (default: 1000)",
    )
    parser.add_argument("--plot", default=None, help="save a plot here")
    args = parser.parse_args()

    gesture_dir = os.path.expanduser(args.gesture_dir or get_gesture_dir())
    cam_uid = resolve_cam_uid(args.camera, gesture_dir)
    model, _, _, held_out = cross_validate(
        cam_uid, gesture_dir, args.test_ratio, steps=args.steps
    )
    if args.plot:
        plot_held_out(model_predictor(model, cam_uid), held_out, args.plot)
        rich.print(f"Saved plot: {args.plot}")


if __name__ == "__main__":
    np.set_printoptions(precision=3, suppress=True)
    main()
