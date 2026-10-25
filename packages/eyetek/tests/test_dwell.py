import numpy as np
import pytest

from eyetek.dwell import (
    DWELL_PRESETS,
    DWELL_PRESETS_DEFAULT_INDEX,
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
