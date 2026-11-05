"""
Train the base gaze model from scratch: `eyetek train-tracking`.

The base model ships with Eyetek, and is what every calibration starts
from. It's trained on recordings of fixed targets from as many users,
cameras and computers as are at hand: every recording's camera becomes a
run with its own screen geometry, so that what the network learns is the
gaze itself rather than one setup. Recordings in all three formats can be
mixed: the v1 pickles, the v2 npz files, and the current folders (which
`eyetek serve` records).

    eyetek train-tracking -o base.pt
    eyetek train-tracking old/*.npz --camera-specs cameras.json -o base.pt

Without paths, the target recordings in the recordings folder are used
(those the web app's Record targets makes, which say so in their extra
info); other recordings there, such as the Monitor page's, are left out.
Older recordings say nothing about their cameras, so a specs file (JSON)
can describe them, by camera UID or by the identifying string of an older
recording: the angles of view ("fov": {"640x480": [horizontal, vertical]}
in degrees, which are then fixed rather than learned), whether the camera
is fixed to the screen ("fixed": true, as a laptop's, so that its runs
share one screen geometry), and "aliases" (other identifiers of the same
camera). The recipe is the one the shipped base model was trained with.
"""

import argparse
import json
import logging
import os
import sys
import time

import numpy as np
import rich
import torch

from ..common import get_record_dir
from ..device import DEVICE_ENV_VAR, DEVICE_TYPES, get_device
from .intrinsics import _validate_cam_uid, camera_specs_of, merge_camera_specs
from .model import AccLoss, Model
from .run_data import load_runs
from .torch import DefaultCallback, OneCycleLearner, generic_epoch


logger = logging.getLogger(__name__)


# The recipe of the shipped base model
EPOCHS = 300
MAX_LR = 0.03
BATCH_SIZE = 5000
SPLIT_RATIO = 0.75


def load_camera_specs(path):
    """Camera specs from a JSON file (see the module docstring)."""
    with open(os.path.expanduser(path)) as f:
        specs = json.load(f)
    if not isinstance(specs, dict) or not all(
        isinstance(spec, dict) for spec in specs.values()
    ):
        raise ValueError(f"{path}: expected an object of camera specs")
    return specs


def assumed_density(run):
    """Whether the run's screen density (hence cm per pixel) was guessed."""
    return run.density_source == "assumed"


def recorded_for_targets(run):
    """Whether the run's recording is one of the web app's target ones."""
    raw = run.raw.data if run.raw is not None else {}
    meta = raw.get("meta") if isinstance(raw, dict) else None
    extra = (meta or {}).get("extra") or {}
    return extra.get("purpose") == "targets"


def load_training_runs(data_paths):
    """
    The runs to train on: the recordings at `data_paths`, or, with none,
    the target recordings in the recordings folder. Fixations with faces
    only, and oldest first.
    """
    paths = [os.path.expanduser(p) for p in data_paths]
    data_filter = None
    if not paths:
        paths = [get_record_dir()]

        def data_filter(run):
            return run if recorded_for_targets(run) else None

    run_arr = load_runs(
        *paths,
        exclude_moving=True,
        require_landmarks=True,
        data_filter=data_filter,
    )
    return [
        run
        for run in run_arr
        if run.target_coord is not None and len(run.target_coord)
    ]


def _cache_metrics(outputs, cache=None, **kwargs):
    # The loss's parts, computed on the way, as the epoch's metrics
    return dict(cache or {})


class TrainingCallback(DefaultCallback):
    """
    Prints each epoch's losses, regularizers and learning rate (unless
    quiet), counts the epochs done, and calls `on_epoch` if given.
    """

    def __init__(self, quiet=False, on_epoch=None, **kwargs):
        super().__init__(**kwargs)
        self.quiet = quiet
        self.on_epoch = on_epoch
        self.epochs_done = 0

    def __call__(self, result, **kwargs):
        self.epochs_done = result.epoch + 1
        if not self.quiet:
            self.print_epoch_result(result, **kwargs)
        if self.on_epoch:
            self.on_epoch(result, **kwargs)
        if self.save_hook:
            self.save_hook(kwargs.get("model"), result)

    def get_mean_metric(self, results, key):
        values = [x.metrics[key] for x in results if key in x.metrics]
        return torch.tensor(values).mean() if values else float("nan")

    def format_epoch_result(self, result, **kwargs):
        parts = super().format_epoch_result(result, **kwargs)
        train = result.train_results
        lr = self.get_mean_metric(train, "lr")
        head_reg = self.get_mean_metric(train, "head_reg")
        gaze_reg = self.get_mean_metric(train, "gaze_reg")
        b = self.wrap_bold
        z = self.wrap_red_green
        parts += [
            f"{b('Reg')}: H={z(head_reg, '%.3f')} G={z(gaze_reg, '%.3f')}",
            f"{b('LR')}: {lr:.6f}",
        ]
        return parts


def _mean_loss(model, criterion, loader, device):
    results = generic_epoch(
        model=model,
        criterion=criterion,
        loader=loader,
        train=False,
        device=device,
    )
    return float(torch.tensor([x.loss for x in results]).mean())


def choose_default_run(system, run_arr, run_ids, camera_specs, camera=None):
    """
    The run the model uses when given no run IDs: the first run of
    `camera` (a UID, UID prefix, or older recording's camera string) if
    given, else of the first camera fixed to its screen, else the first.
    """
    cam_ids = [int(system.run_to_cam[run_id]) for run_id in run_ids]
    if camera:
        wanted = None
        try:
            wanted = system.get_cam_id_from_uid(camera)
        except (ValueError, TypeError):
            matches = [
                cam_id
                for run, cam_id in zip(run_arr, cam_ids)
                if run.camera_uid.startswith(camera)
                or _validate_cam_uid(run.camera_uid)
                == _validate_cam_uid(camera)
            ]
            if matches:
                wanted = matches[0]
        if wanted is None:
            cameras = sorted({run.camera_uid for run in run_arr})
            raise ValueError(
                f"Default camera {camera!r} isn't in the recordings, whose "
                f"cameras are: {', '.join(cameras)}"
            )
        return run_ids[cam_ids.index(wanted)]
    for run, run_id in zip(run_arr, run_ids):
        spec = camera_specs.get(_validate_cam_uid(run.camera_uid), {})
        if spec.get("fixed"):
            return run_id
    return run_ids[0]


def train_base_model(
    data_paths,
    out_path,
    camera_specs=None,
    epochs=EPOCHS,
    max_lr=MAX_LR,
    batch_size=BATCH_SIZE,
    split_ratio=SPLIT_RATIO,
    seed=0,
    default_camera=None,
    allow_assumed_density=False,
    model_kwargs=None,
    quiet=False,
    callback=None,
):
    """
    Train a base gaze model on the recordings at `data_paths` (files or
    folders of them, in any format), with the given camera specs (see
    load_camera_specs) added to what the recordings say, and save it to
    `out_path` with its training details (loss, val_loss, runs, ...).
    Returns those details. Recordings whose screen density was assumed
    are refused unless `allow_assumed_density`, as their targets' sizes
    in centimetres are guesses. A keyboard interrupt saves the model as
    it is (`interrupted` is then set in the details).
    """
    run_arr = load_training_runs(data_paths)
    if not run_arr:
        raise ValueError("No recordings with targets and faces found")

    assumed = sorted(
        {
            os.path.basename(run.raw.path)
            for run in run_arr
            if assumed_density(run)
        }
    )
    if assumed and not allow_assumed_density:
        raise ValueError(
            "The screen density of these recordings was assumed rather "
            "than measured, so their targets' positions in centimetres "
            f"are guesses: {', '.join(assumed)}. Measure the screen in "
            "the settings before recording, or allow them with "
            "--allow-assumed-density."
        )
    elif assumed:
        logger.warning("Using recordings of assumed density: %s", assumed)

    camera_specs = merge_camera_specs(camera_specs_of(run_arr), camera_specs)

    # A fresh model, sized for the runs and cameras with room to spare
    # (calibrations add runs later)
    torch.manual_seed(seed)
    np.random.seed(seed)
    n_cams = len({_validate_cam_uid(run.camera_uid) for run in run_arr})
    kwargs = dict(
        max_runs=max(Model.DEFAULTS["max_runs"], 2 * len(run_arr) + 2),
        max_cams=max(Model.DEFAULTS["max_cams"], 2 * n_cams + 2),
    )
    kwargs.update(model_kwargs or {})
    model = Model(**kwargs)
    device = get_device()
    model.to(device)

    # Register the runs and cameras, and prepare the data
    train_loader, test_loader = model.data_manager.get_data_loaders(
        runs=run_arr,
        camera_specs=camera_specs,
        batch_size=batch_size,
        split_ratio=split_ratio,
    )
    run_ids = model.data_manager.run_ids
    system = model.system
    default_run = choose_default_run(
        system, run_arr, run_ids, camera_specs, camera=default_camera
    )
    system.set_default_run_id(default_run)
    runs = []
    for run, run_id in zip(run_arr, run_ids):
        cam_id = int(system.run_to_cam[run_id])
        runs.append(
            dict(
                run_id=run_id,
                run_uid=run.run_uid,
                camera_uid=run.camera_uid,
                cam_id=cam_id,
                fov_fixed=bool(system.cam_fov_fixed[cam_id, 0]),
                screen_id=int(system.run_to_screen[run_id]),
                created=int(run.created),
                rows=int(len(run.target_coord)),
                path=os.path.basename(run.raw.path),
            )
        )
        logger.info(
            "Run %i: camera %s (%i), %i rows, %s",
            run_id,
            run.camera_uid[:16],
            cam_id,
            len(run.target_coord),
            os.path.basename(run.raw.path),
        )
    logger.info("Default run: %i", default_run)

    # Train
    learner = OneCycleLearner(max_epochs=epochs, max_lr=max_lr)
    criterion = AccLoss()
    progress = TrainingCallback(quiet=quiet, on_epoch=callback)
    interrupted = False
    try:
        learner(
            model=model,
            train_loader=train_loader,
            test_loader=test_loader,
            criterion=criterion,
            metrics=_cache_metrics,
            callback=progress,
        )
    except KeyboardInterrupt:
        interrupted = True
        logger.warning(
            "Interrupted after %i epochs; saving the model as it is",
            progress.epochs_done,
        )

    # The final losses: the eyes' mean absolute error in cm, without the
    # training regularizers
    loss = _mean_loss(model, criterion, train_loader, device)
    val_loss = None
    if test_loader is not None:
        val_loss = _mean_loss(model, criterion, test_loader, device)
    logger.info("Final loss: %0.3f (validation: %s)", loss, val_loss)

    details = dict(
        created_ms=int(time.time() * 1000),
        loss=loss,
        val_loss=val_loss,
        epochs=progress.epochs_done,
        max_epochs=epochs,
        max_lr=max_lr,
        batch_size=batch_size,
        split_ratio=split_ratio,
        seed=seed,
        interrupted=interrupted,
        default_run_id=int(default_run),
        runs=runs,
    )
    out_path = os.path.expanduser(out_path)
    model.save(out_path, save_json=True, **details)
    return dict(path=out_path, **details)


def add_device_argument(parser):
    parser.add_argument(
        "--device",
        choices=DEVICE_TYPES,
        help=f"torch device (default: ${DEVICE_ENV_VAR}, else CUDA if "
        "available, else the CPU)",
    )


def apply_device_argument(args):
    if args.device:
        os.environ[DEVICE_ENV_VAR] = args.device


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[1],
        epilog=__doc__.split("\n\n", 1)[1],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="recordings, or folders of them (default: the target "
        "recordings in the recordings folder)",
    )
    parser.add_argument(
        "-o", "--out", help="model file to write (default: base_<time>.pt)"
    )
    parser.add_argument(
        "--camera-specs",
        metavar="FILE",
        help="JSON file describing the recordings' cameras",
    )
    parser.add_argument(
        "--default-camera",
        metavar="CAMERA",
        help="camera whose first run is the model's default (UID or prefix; "
        "default: the first camera fixed to its screen, else the first)",
    )
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    parser.add_argument("--max-lr", type=float, default=MAX_LR)
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument(
        "--split",
        type=float,
        default=SPLIT_RATIO,
        help="share of the rows trained on, the rest validating "
        f"(default: {SPLIT_RATIO})",
    )
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--allow-assumed-density",
        action="store_true",
        help="also train on recordings whose screen density was guessed",
    )
    add_device_argument(parser)
    parser.add_argument("-q", "--quiet", action="store_true")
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
    out_path = args.out or f"base_{int(time.time())}.pt"
    try:
        details = train_base_model(
            args.paths,
            out_path,
            camera_specs=camera_specs,
            epochs=args.epochs,
            max_lr=args.max_lr,
            batch_size=args.batch_size,
            split_ratio=args.split,
            seed=args.seed,
            default_camera=args.default_camera,
            allow_assumed_density=args.allow_assumed_density,
            quiet=args.quiet,
        )
    except (ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    val = details["val_loss"]
    val = "none" if val is None else f"{val:.3f}"
    rich.print(
        f"Trained on {len(details['runs'])} runs for {details['epochs']} "
        f"epochs: loss {details['loss']:.3f}, validation loss {val}"
        + (" [red](interrupted)[/red]" if details["interrupted"] else "")
    )
    rich.print(f"Saved base model: {details['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
