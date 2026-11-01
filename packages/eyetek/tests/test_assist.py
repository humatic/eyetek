import dataclasses

import numpy as np
import pytest

from eyetek.assist import (
    FULL_LEAN,
    REACH,
    STALE_AFTER,
    AssistFilter,
    max_offset,
)
from eyetek.body import DEFAULT_SENSITIVITY
from eyetek.inference import AssistAggregator
from eyetek.messages import FilteredPosition, Joystick, JoystickType


HOME = (10.0, 10.0)


def test_follows_the_head_and_eyes_at_rest():
    f = AssistFilter()
    np.testing.assert_array_equal(f.position(0, HOME), HOME)
    f.joystick(0, (0.0, 0.0))
    np.testing.assert_array_equal(f.position(33, (12.0, 9.0)), (12, 9))


def test_leaning_offsets_the_cursor():
    f = AssistFilter()
    f.joystick(0, (0.2, -0.1))  # leaning right and forward
    np.testing.assert_allclose(f.position(33, HOME), (12, 9))
    # The head and eyes still move it, offset alike
    np.testing.assert_allclose(f.position(66, (20.0, 5.0)), (22, 4))

    # Sitting back up, it's where the head and eyes put it again
    f.joystick(66, (0.0, 0.0))
    np.testing.assert_array_equal(f.position(100, HOME), HOME)


def test_the_offset_is_limited_by_the_sensitivity():
    largest = REACH * DEFAULT_SENSITIVITY * FULL_LEAN
    assert max_offset() == largest == pytest.approx(6)
    assert max_offset(0.2) == pytest.approx(2 * largest)

    f = AssistFilter()
    f.joystick(0, (0.0, 2.0))  # far past FULL_LEAN
    np.testing.assert_allclose(f.position(33, HOME), (10, 10 + largest))
    assert AssistFilter(sensitivity=0.2).max_offset == max_offset(0.2)


def test_a_stale_joystick_offsets_nothing():
    f = AssistFilter()
    f.joystick(0, (0.2, 0.0))
    assert f.position(STALE_AFTER * 1000, HOME)[0] == pytest.approx(12)
    stale = (STALE_AFTER + 0.1) * 1000
    np.testing.assert_array_equal(f.position(stale, HOME), HOME)


def test_assist_aggregator():
    agg = AssistAggregator()
    face = FilteredPosition(1000, *[HOME, (0.1, 0.1)] * 4)
    assert agg.proc_position(face) == face

    velocity = (0.2, 0.0)
    joystick = Joystick(1000, JoystickType.BODY, (5.0, 0.0), velocity, True)
    assert agg.proc_joystick(joystick) is None
    assisted = agg.proc_position(dataclasses.replace(face, timestamp=1033))
    # Only the mixed position is offset: the face's components stay
    assert assisted.mixed_pos == pytest.approx((12, 10))
    assert assisted.head_pos == HOME and assisted.mixed_var == (0.1, 0.1)
