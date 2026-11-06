"""
Measure a gaze model's accuracy on recordings: `eyetek evaluate-tracking`.

    eyetek evaluate-tracking RECORDINGS... [--model MODEL.pt] [--fused]

For each run (a recording's camera), the error between the model's
estimates and the targets over the recording's fixations (moving targets
are left out, as in training): the loss as training measures it (the mean
absolute error of each eye, per axis, in cm), and the distance from the
two eyes' average to the target (mean and median, in cm and in pixels).
Runs the model was trained on go through their own run; any other goes
through the run inference would use for its camera (its newest run, or
one seeded for a camera the model doesn't know), so a calibration
recording measures the camera's calibration, and a recording from a new
setup shows what the base model gives before calibration.

With --fused, the estimates also go through the position filter as the
pipeline runs it (fusing eyes and head with its default weights, in time
order, lag included), which is what an app sees.
"""

import argparse
import json
import logging
import os
import sys

import numpy as np
import rich
import torch

from ..inference import RawPositionAggregator
from ..messages import RawPosition, RawPositionPart
from .data_manager import DictDataLoader, ModelDataset, prep_input_data
from .intrinsics import _validate_cam_uid, camera_specs_of, merge_camera_specs
from .model import load_model
from .run_data import load_runs
from .torch import quick_eval


logger = logging.getLogger(__name__)


def _fused_error(run, screen, targets):
    """Distances of the pipeline's filtered position to the targets."""
    timestamps = run.timestamps
    if timestamps is None:
        return None
    aggregator = RawPositionAggregator()
    zero = (0.0, 0.0, 0.0)
    mixed = np.empty((len(timestamps), 2))
    for i in np.argsort(timestamps, kind="stable"):
        parts = [
            RawPositionPart(
                screen=tuple(screen[i, j].tolist()),
                pos=zero,
                ori=zero,
                rel_ori=zero,
            )
            for j in range(3)
        ]
        msg = RawPosition(run.camera_uid, int(timestamps[i]), *parts)
        mixed[i] = aggregator(msg).mixed_pos
    return np.linalg.norm(mixed - targets.numpy(), axis=1)


def evaluate_runs(model, run_arr, camera_specs=None, fused=False):
    """
    Evaluate the model on each run (see the module docstring); returns a
    dict of figures per run, in order. The model may gain runs (in memory)
    for cameras it doesn't know.
    """
    system = model.system
    camera_specs = merge_camera_specs(camera_specs_of(run_arr), camera_specs)
    results = []
    for run in run_arr:
        name = os.path.basename(run.raw.path)
        if not len(run.target_coord):
            logger.warning(
                "%s: no fixations for camera %s", name, run.camera_uid
            )
            continue
        spec = camera_specs.get(_validate_cam_uid(run.camera_uid))
        try:
            run_id = system.run_registry.find(bytes.fromhex(run.run_uid))
            trained = True
            if system.is_untrained_run(run_id):
                # A calibration made before runs were routed per camera
                # trained the default run, which inference uses instead
                run_id = system.resolve_camera_run(run.camera_uid, spec=spec)
        except ValueError:
            run_id = system.resolve_camera_run(run.camera_uid, spec=spec)
            trained = False

        data = prep_input_data(run, run_ids=run_id)
        dataset = ModelDataset(data)
        loader = DictDataLoader(dataset, batch_size=5000, shuffle=False)
        output = quick_eval(model, loader)
        screen = output["screen"].cpu()  # [rows, (eye_l, eye_r, head), xy]
        targets = data[0]  # cm from the screen's top left corner
        loss = float((screen[:, :2] - targets.unsqueeze(1)).abs().mean())
        eyes = screen[:, :2].mean(1)
        dist = torch.linalg.norm(eyes - targets, dim=1).numpy()
        result = dict(
            recording=name,
            camera_uid=run.camera_uid,
            run_id=int(run_id),
            trained=trained,
            rows=int(len(dist)),
            loss=loss,
            dist_mean=float(dist.mean()),
            dist_median=float(np.median(dist)),
            px_mean=float(dist.mean() * run.ppcm),
        )
        if fused:
            fused_dist = _fused_error(run, screen, targets)
            result["fused_mean"] = (
                None if fused_dist is None else float(fused_dist.mean())
            )
            result["fused_median"] = (
                None if fused_dist is None else float(np.median(fused_dist))
            )
        results.append(result)
    return results


def _total(results):
    """The figures over all runs' rows together (means weighted by rows)."""
    rows = sum(r["rows"] for r in results)
    if not rows:
        return dict(rows=0)
    total = dict(rows=rows)
    for key in ("loss", "dist_mean", "px_mean", "fused_mean"):
        values = [
            (r[key], r["rows"]) for r in results if r.get(key) is not None
        ]
        if values:
            weight = sum(n for _, n in values)
            total[key] = sum(v * n for v, n in values) / weight
    return total


def print_report(results, total):
    from rich.table import Table

    table = Table(box=None, pad_edge=False)
    fused = any("fused_mean" in r for r in results)
    for name in ("Recording", "Camera", "Run", "Rows"):
        table.add_column(name)
    columns = ["Loss", "Dist", "Median", "Pixels"] + (
        ["Fused"] if fused else []
    )
    for name in columns:
        table.add_column(name, justify="right")

    def fmt(value, unit=""):
        return "-" if value is None else f"{value:.2f}{unit}"

    for r in results:
        run = str(r["run_id"]) + ("" if r["trained"] else " (camera's)")
        cells = [
            r["recording"],
            r["camera_uid"][:16],
            run,
            str(r["rows"]),
            fmt(r["loss"]),
            fmt(r["dist_mean"], " cm"),
            fmt(r["dist_median"], " cm"),
            fmt(r["px_mean"], " px"),
        ]
        if fused:
            cells.append(fmt(r.get("fused_mean"), " cm"))
        table.add_row(*cells)
    if len(results) > 1:
        cells = [
            "[bold]All[/bold]",
            "",
            "",
            str(total["rows"]),
            fmt(total.get("loss")),
            fmt(total.get("dist_mean"), " cm"),
            "",
            fmt(total.get("px_mean"), " px"),
        ]
        if fused:
            cells.append(fmt(total.get("fused_mean"), " cm"))
        table.add_row(*cells)
    rich.print(table)


def main():
    from .train import (
        add_device_argument,
        apply_device_argument,
        load_camera_specs,
    )

    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[1],
        epilog=__doc__.split("\n\n", 1)[1],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "paths", nargs="+", help="recordings, or folders of them"
    )
    parser.add_argument(
        "--model", help="the gaze model to evaluate (default: the base model)"
    )
    parser.add_argument(
        "--camera-specs",
        metavar="FILE",
        help="JSON file describing the recordings' cameras (see "
        "train-tracking)",
    )
    parser.add_argument(
        "--fused",
        action="store_true",
        help="also measure the pipeline's filtered position",
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    add_device_argument(parser)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    apply_device_argument(args)
    camera_specs = None
    if args.camera_specs:
        camera_specs = load_camera_specs(args.camera_specs)
    try:
        paths = [os.path.expanduser(p) for p in args.paths]
        run_arr = load_runs(
            *paths, exclude_moving=True, require_landmarks=True
        )
        if not run_arr:
            raise ValueError("No recordings with targets and faces found")
        model = load_model(path=args.model)
    except (ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    results = evaluate_runs(
        model, run_arr, camera_specs=camera_specs, fused=args.fused
    )
    total = _total(results)
    if args.json:
        print(json.dumps(dict(runs=results, total=total), indent=2))
    else:
        print_report(results, total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
