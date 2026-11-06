import numpy as np
import pytest

from eyetek.dwell import (
    DWELL_PRESETS,
    DWELL_PRESETS_DEFAULT_INDEX,
    CameraDwell,
    DwellAccumulator,
    DwellFilter,
    RollingMedian,
)


FPS = 30


def frames(duration, start=0.0):
    return start + np.arange(int(duration * FPS)) / FPS


def test_filter_needs_two_samples():
    f = DwellFilter()
    assert f(0.0, (1.0, 1.0)) == 0.0


def test_filter_stationary_is_stable():
    f = DwellFilter()
    for t in frames(1.0):
        stability = f(t, (5.0, 5.0))
    assert stability == pytest.approx(1.0)


def test_filter_fast_motion_is_unstable():
    f = DwellFilter()
    for t in frames(1.0):
        stability = f(t, (20.0 * t, 0.0))  # 20 cm/s
    assert stability < 0.01


def test_filter_validates_arguments():
    with pytest.raises(ValueError):
        DwellFilter(window_dur=0)
    with pytest.raises(ValueError):
        DwellFilter()(0.0, (1.0, 2.0, 3.0))


def test_accumulator_fills_over_dwell_time_and_drains():
    acc = DwellAccumulator(dwell_time=2.0)
    for t in frames(1.0):
        value = acc(t, (5.0, 5.0))
    assert 0.35 < value < 0.6
    for t in frames(1.5, start=1.0):
        value = acc(t, (5.0, 5.0))
    assert value == 1.0
    for t in frames(1.0, start=2.5):
        value = acc(t, (20.0 * t, 0.0))
    assert value < 1.0
    acc.reset()
    assert acc(4.0, (0.0, 0.0)) == 0.0


def test_presets_are_valid():
    assert DWELL_PRESETS[DWELL_PRESETS_DEFAULT_INDEX]["label"] == "Default"
    labels = [p["label"] for p in DWELL_PRESETS]
    assert len(set(labels)) == len(labels)
    for preset in DWELL_PRESETS:
        DwellAccumulator(**preset["dwell_kwargs"])


def test_rolling_median():
    # Note: start well after t=0, since unused buffer rows have t=0 and would
    # otherwise fall inside the window
    rm = RollingMedian(size=2, limit=1.0)
    for i, t in enumerate(frames(0.5, start=100.0)):
        med, err, n = rm(np.array([i % 3, 10.0]), t)
    assert n == len(frames(0.5))
    np.testing.assert_allclose(med, (1.0, 10.0))
    assert err > 0


# --- Dwell per camera -------------------------------------------------------


def raw_position(camera, t, xy):
    """A camera's raw position at time t (s): both eyes and head at xy."""
    from eyetek.messages import RawPosition, RawPositionPart

    zero = (0.0, 0.0, 0.0)
    part = RawPositionPart(screen=tuple(xy), pos=zero, ori=zero, rel_ori=zero)
    return RawPosition(camera, int(round(t * 1000)), part, part, part)


def position_filter():
    # As the calibration session filters each camera's positions
    from eyetek.inference import calibration_position_filter

    return calibration_position_filter()


def gaze(cameras, duration, start=0.0, seed=0):
    """
    Interleaved raw positions of cameras {uid: (center, jitter in cm)} at
    30 fps each, a few ms apart, in time order.
    """
    rng = np.random.default_rng(seed)
    messages = []
    for k, (uid, (center, jitter)) in enumerate(cameras.items()):
        for t in frames(duration, start + 0.007 * k):
            xy = np.array(center) + rng.uniform(-jitter, jitter, 2)
            messages.append(raw_position(uid, t, xy))
    return sorted(messages, key=lambda m: m.timestamp)


def test_one_cameras_dwell_is_the_pipelines():
    # The pipeline's position filter, then one accumulator: as calibration
    # measured dwell before cameras were measured apart
    messages = gaze({"a": ((10.0, 10.0), 0.2)}, 3.0)
    dwell = CameraDwell(position_filter, cameras=["a"])
    pipeline_filter, accumulator = position_filter(), DwellAccumulator()
    for msg in messages:
        position = pipeline_filter(msg)
        expected = accumulator(position.timestamp / 1000, position.mixed_pos)
        assert dwell.add(msg) == expected
    assert dwell.value == 1.0


def test_several_cameras_dwell_where_their_fused_position_cant():
    # Before calibration, each camera's estimate of the same steady gaze sits
    # elsewhere; fused, the position jumps between them
    cameras = {"a": ((10.0, 10.0), 0.2), "b": ((25.0, 4.0), 0.2)}
    messages = gaze(cameras, 3.0)
    fused_filter, fused = position_filter(), DwellAccumulator()
    for msg in messages:
        position = fused_filter(msg)
        fused(position.timestamp / 1000, position.mixed_pos)
    assert fused.value < 0.2

    dwell = CameraDwell(position_filter, cameras=["a", "b"])
    values = [dwell.add(msg) for msg in messages]
    assert values[-1] == 1.0
    # Within the dwell time (2.5 s), as with one camera
    first_full = messages[values.index(1.0)].timestamp / 1000
    assert first_full == pytest.approx(2.5, abs=0.15)


def test_every_camera_must_dwell():
    # One camera's gaze holds still, the other's wanders: no dwell
    dwell = CameraDwell(position_filter, cameras=["a", "b"])
    steady, wandering = ((10.0, 10.0), 0.2), ((25.0, 4.0), 8.0)
    for msg in gaze(dict(a=steady, b=wandering), 3.0):
        value = dwell.add(msg)
    assert dwell.dwelling("a") == 1.0
    assert value == dwell.dwelling("b") < 0.5

    # Once the other's holds still too, it fills (in the dwell time, once
    # its position filter's window has let go of the wandering)
    for msg in gaze(dict(a=steady, b=steady), 4.0, start=3.0, seed=1):
        value = dwell.add(msg)
    assert value == 1.0

    # A new target: every camera starts over
    dwell.reset()
    assert dwell.value == 0.0


def test_a_camera_without_the_face_isnt_dwelling():
    steady = ((10.0, 10.0), 0.2)
    # Not seen yet
    dwell = CameraDwell(position_filter, cameras=["a", "b"])
    for msg in gaze(dict(a=steady), 3.0):
        dwell.add(msg)
    assert dwell.dwelling("a") == 1.0 and dwell.value == 0.0

    # Seen, then not for over a second (stale_after) while the other is
    dwell = CameraDwell(position_filter, cameras=["a", "b"])
    for msg in gaze(dict(a=steady, b=steady), 3.0):
        dwell.add(msg)
    assert dwell.value == 1.0
    for msg in gaze(dict(a=steady), 1.5, start=3.0):
        dwell.add(msg)
    assert dwell.dwelling("b") == 0.0 and dwell.value == 0.0


def test_positions_are_filtered_but_not_measured_while_eyes_move():
    dwell = CameraDwell(position_filter)
    messages = gaze({"a": ((10.0, 10.0), 0.2)}, 3.0)
    for msg in messages[:30]:
        assert dwell.add(msg, measure=False) is None
    assert dwell.value == 0.0
    for msg in messages[30:]:
        value = dwell.add(msg)
    assert 0.0 < value < 1.0  # 2 s measured, of the 2.5 s needed
