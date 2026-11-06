"""The dwell calibration filter: which rows of a recording to train on."""

from types import SimpleNamespace

import numpy as np

from eyetek.model.finetuner import DwellDataFilter
from eyetek.model.run_data import RunData


CAM = "cam1"
STEP_MS = 50
PER_TARGET = 80  # samples per target: 4 s
TARGETS = [(0.0, 0.0), (30.0, 0.0), (30.0, 20.0)]


def gaze(timestamps, targets, settled, rng):
    """
    Positions (cm): on the target, give or take a little, in each target's
    `settled` part (a slice of its samples), wandering elsewhere.
    """
    positions = np.empty((len(timestamps), 2))
    for i, target in enumerate(TARGETS):
        rows = slice(i * PER_TARGET, (i + 1) * PER_TARGET)
        wander = np.array(target) + rng.uniform(-15, 15, (PER_TARGET, 2))
        close = np.array(target) + rng.uniform(-0.2, 0.2, (PER_TARGET, 2))
        part = positions[rows]
        part[:] = wander
        part[settled] = close[settled]
    return positions


def recording(raw_settled=None, fused_settled=None, seed=0):
    """A run of the 3 targets, with the camera's own and fused positions."""
    rng = np.random.default_rng(seed)
    n = len(TARGETS) * PER_TARGET
    timestamps = 1000 + STEP_MS * np.arange(n)
    targets = np.repeat(np.array(TARGETS), PER_TARGET, axis=0)
    camera = {}
    if raw_settled is not None:
        eyes = gaze(timestamps, targets, raw_settled, rng)
        camera = dict(
            raw_ts=timestamps.copy(),
            raw_eye_l_screen=eyes + [0.1, 0],
            raw_eye_r_screen=eyes - [0.1, 0],
            raw_head_screen=eyes + [3.0, -2.0],
        )
    positions = None
    if fused_settled is not None:
        positions = dict(
            pos_ts=timestamps.copy(),
            mixed_pos=gaze(timestamps, targets, fused_settled, rng),
        )
    raw = SimpleNamespace(
        data=dict(cameras={CAM: camera}, positions=positions, meta={}),
        path="record_1",
    )
    fields = {name: None for name in RunData._fields}
    fields.update(
        run_uid="1" * 32,
        camera_uid=CAM,
        record_uid="1" * 32,
        created=1000,
        ppcm=40.0,
        raw=raw,
        timestamps=timestamps,
        target_origin=np.zeros((n, 2)),
        target_coord=targets * 40.0,
        target_vel=np.zeros((n, 2)),
        target_moving=np.zeros(n, dtype=bool),
    )
    return RunData(**fields)


def kept_parts(run, kept):
    """Which samples of each target the filter kept: (first, last) each."""
    parts = []
    for i in range(len(TARGETS)):
        rows = slice(i * PER_TARGET, (i + 1) * PER_TARGET)
        mask = np.isin(run.timestamps[rows], kept.timestamps)
        assert mask.any()
        parts.append(
            (int(mask.argmax()), int(len(mask) - mask[::-1].argmax()))
        )
    return parts


def test_positions_are_the_cameras_own_when_recorded():
    # Its estimates filtered as the calibration session filters them, which
    # for one camera is the pipeline's filtered position
    from eyetek.inference import calibration_position_filter
    from eyetek.messages import RawPosition, RawPositionPart

    last = slice(PER_TARGET - 50, PER_TARGET)
    run = recording(raw_settled=last, fused_settled=last)
    camera = run.raw.data["cameras"][CAM]
    pipeline_filter, expected = calibration_position_filter(), []
    for i, t in enumerate(camera["raw_ts"]):
        parts = [
            RawPositionPart(
                screen=tuple(camera[f"raw_{part}_screen"][i]),
                pos=(0.0, 0.0, 0.0),
                ori=(0.0, 0.0, 0.0),
                rel_ori=(0.0, 0.0, 0.0),
            )
            for part in ("eye_l", "eye_r", "head")
        ]
        msg = RawPosition(CAM, int(t), *parts)
        expected.append(pipeline_filter(msg).mixed_pos)
    ts, pos = DwellDataFilter()._extract_fpos(run)
    np.testing.assert_array_equal(ts, run.timestamps)
    np.testing.assert_allclose(pos, expected)
    # Eyes only: the head is left out
    camera["raw_head_screen"] = camera["raw_head_screen"] + 50
    np.testing.assert_array_equal(DwellDataFilter()._extract_fpos(run)[1], pos)

    # Recordings from before they were recorded: the fused positions
    run = recording(raw_settled=None, fused_settled=last)
    ts, pos = DwellDataFilter()._extract_fpos(run)
    np.testing.assert_array_equal(ts, run.timestamps)
    np.testing.assert_array_equal(pos, run.raw.data["positions"]["mixed_pos"])


def test_the_dwell_at_the_end_of_each_target_is_kept():
    # The camera's gaze settles on each target in its last 2.5 s (a target
    # ends once the dwell completes); the fused positions aren't recorded
    last = slice(PER_TARGET - 50, PER_TARGET)
    run = recording(raw_settled=last)
    kept = DwellDataFilter(window_dur=2.5)(run)
    assert 0 < len(kept.timestamps) < len(run.timestamps)
    for start, end in kept_parts(run, kept):
        assert start >= PER_TARGET - 52  # the window, give or take a sample
        assert end >= PER_TARGET - 5  # up to the outliers dropped
    assert len(kept.target_coord) == len(kept.timestamps)
    assert kept.face_landmarks is None
