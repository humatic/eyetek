"""
How far off each camera's calibration is, across the screen: an error map.

A tracking calibration's targets are the screen's four corners. Measured
on its own recording's dwell rows (as `eyetek evaluate-tracking`
measures), the calibration's root-mean-square error at each corner, for
each part (left eye, right eye, head), makes a map: between the corners
the error is interpolated bilinearly, and beyond them the nearest edge's
is used. When several cameras track, the position filter weights each
camera's estimate by its map at the fused position (see
FuseCoordinateStreams), so that each part of the screen leans on the
cameras that see it best. The model and its training are left as they
are: maps are worked out afterwards, from what the calibration already
recorded.
"""

import logging
import os

import numpy as np


logger = logging.getLogger(__name__)


PARTS = ("eye_l", "eye_r", "head")

# Kept with a calibration's metadata (the registry's sidecar file)
META_KEY = "error_map"
VERSION = 1


def compute_error_map(model_path, recording_path, camera_uid, dwell_time):
    """
    A calibration's error map, from its model and recording: {"version",
    "corners": [[x, y] cm, ...], "rms": {part: [cm per corner]}}, corners
    in screen cm. None if the recording's targets aren't four corners.
    """
    from .model import load_model
    from .model.data_manager import (
        DictDataLoader,
        ModelDataset,
        prep_input_data,
    )
    from .model.finetuner import DwellDataFilter
    from .model.run_data import load_runs
    from .model.torch import quick_eval

    runs = load_runs(
        recording_path,
        exclude_moving=True,
        require_landmarks=True,
        camera_uids=[camera_uid],
    )
    if len(runs) != 1:
        return None
    kept = DwellDataFilter(window_dur=dwell_time)(runs[0])
    coords = np.unique(kept.target_coord, axis=0)
    if len(coords) != 4:
        return None
    model = load_model(model_path, device="cpu")
    run_id = model.system.resolve_camera_run(camera_uid)
    data = prep_input_data(kept, run_ids=run_id)
    loader = DictDataLoader(ModelDataset(data), batch_size=5000, shuffle=False)
    screen = quick_eval(model, loader)["screen"].cpu().numpy()
    targets = data[0].numpy()  # cm on the screen

    corners, rms = [], {part: [] for part in PARTS}
    for coord in coords:
        rows = np.all(kept.target_coord == coord, axis=1)
        corners.append(targets[rows][0].tolist())
        for i, part in enumerate(PARTS):
            dist = np.linalg.norm(screen[rows, i] - targets[rows], axis=1)
            rms[part].append(float(np.sqrt(np.mean(dist**2))))
    return dict(version=VERSION, corners=corners, rms=rms)


def calibration_error_map(registry, model_id):
    """
    A tracking calibration's error map: from its metadata, else worked out
    from its recording and kept there. None if it can't be (the base
    model, a calibration without its recording, or one not of the four
    corners).
    """
    try:
        info = registry.get("tracking", model_id)
    except KeyError:
        return None
    meta = info.meta or {}
    known = meta.get(META_KEY)
    if isinstance(known, dict) and known.get("version") == VERSION:
        return known
    recording = meta.get("recording")
    if not (recording and info.camera_uid):
        return None
    model_path = registry.path("tracking", model_id)
    recording_path = os.path.join(registry.model_dir("tracking"), recording)
    if not os.path.isdir(recording_path):
        return None
    dwell_time = (meta.get("settings") or {}).get("dwell_time", 2.5)
    try:
        error_map = compute_error_map(
            model_path, recording_path, info.camera_uid, dwell_time
        )
    except Exception:
        logger.exception("Couldn't work out %s's error map", model_id)
        return None
    if error_map is not None:
        registry.register("tracking", model_path, **{META_KEY: error_map})
        logger.info("Worked out %s's error map", model_id)
    return error_map


class ErrorMap:
    """
    An error map (see compute_error_map) to look up: error(part, xy) is
    the calibration's RMS error in cm there, bilinear between the corners
    and the nearest edge's beyond them.
    """

    def __init__(self, data):
        corners = np.asarray(data["corners"], dtype=float)
        self.x0, self.y0 = corners.min(0)
        self.x1, self.y1 = corners.max(0)
        mid = corners.mean(0)
        # Each corner's place in the rectangle: [left/right, top/bottom]
        cells = (corners > mid).astype(int)
        self._grid = {}
        for part in PARTS:
            grid = np.zeros((2, 2))
            for (i, j), value in zip(cells, data["rms"][part]):
                grid[i, j] = value
            self._grid[part] = grid

    def error(self, part, xy):
        u = np.clip((xy[0] - self.x0) / max(self.x1 - self.x0, 1e-6), 0, 1)
        v = np.clip((xy[1] - self.y0) / max(self.y1 - self.y0, 1e-6), 0, 1)
        g = self._grid[part]
        return float(
            g[0, 0] * (1 - u) * (1 - v)
            + g[1, 0] * u * (1 - v)
            + g[0, 1] * (1 - u) * v
            + g[1, 1] * u * v
        )

    def median(self):
        return float(np.median([g for g in self._grid.values()]))


def camera_errors(error_maps):
    """
    For the position filter: error(camera_uid, part, xy) in cm from each
    camera's map, {camera UID: map data}; a camera without one gets the
    median of the others' errors, so it counts as neither better nor
    worse. None when no camera has a map.
    """
    maps = {uid: ErrorMap(data) for uid, data in (error_maps or {}).items()}
    if not maps:
        return None
    neutral = float(np.median([m.median() for m in maps.values()]))

    def error(camera_uid, part, xy):
        found = maps.get(camera_uid)
        return neutral if found is None else found.error(part, xy)

    return error
