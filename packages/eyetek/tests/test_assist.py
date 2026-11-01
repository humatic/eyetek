import dataclasses

import numpy as np
import pytest

from eyetek.assist import (
    DEFAULT_SPEED,
    FADE,
    MAX_CORRECTION,
    MAX_STEERING_SPEED,
    RESET_DISTANCE,
    SPEED_WINDOW,
    STALE_AFTER,
    AssistFilter,
)
from eyetek.inference import AssistAggregator
from eyetek.messages import FilteredPosition, Joystick, JoystickType


HOME = (10.0, 10.0)
FRAME = 1 / 30  # the last frame's velocity moves the cursor in the next
NUDGE = DEFAULT_SPEED * 0.5  # nudged(): all of it, once at rest


def run(f, start, seconds, z=None, velocity=None, rate=30):
    """
    Feed the filter for `seconds` from `start` (s) at `rate` Hz: each frame,
    the joystick's velocity and then the position z (either may be None; z
    may be a function of time). Returns the last cursor and the end time.
    """
    cursor = None
    for i in range(round(seconds * rate)):
        t = start + i / rate
        if velocity is not None:
            v = np.asarray(velocity, dtype=float)
            cursor = f.joystick(t * 1000, v, bool(np.any(v)))
        if z is not None:
            cursor = f.position(t * 1000, z(t) if callable(z) else z)
    return cursor, start + seconds


def nudged(seconds=0.5, velocity=(1.0, 0.0)):
    """A filter at rest at HOME, then steered for `seconds`."""
    f = AssistFilter()
    _, t = run(f, 0, 1, z=HOME, velocity=(0, 0))
    _, t = run(f, t, seconds, z=HOME, velocity=velocity)
    return f, t


def test_follows_the_head_and_eyes_at_rest():
    f = AssistFilter()
    assert f.joystick(0, (1.0, 0.0), True) is None  # no position yet
    cursor, t = run(f, 0, 1, z=HOME)
    np.testing.assert_allclose(cursor, HOME)

    def moving(t):
        return (10 + 10 * (t - 1), 10.0)

    cursor, t = run(f, t, 1, z=moving, velocity=(0, 0))
    np.testing.assert_allclose(cursor, moving(t - 1 / 30), atol=0.05)


def test_a_nudge_sticks():
    f, t = nudged(0.5)
    cursor = f.cursor
    moved = DEFAULT_SPEED * (0.5 - FRAME)
    assert cursor[0] == pytest.approx(10 + moved, abs=0.01)
    assert cursor[1] == pytest.approx(10, abs=0.01)
    # At rest again, it stays (fading slowly) though the tracker doesn't
    # move, and the last step isn't pulled back
    cursor, _ = run(f, t, 2, z=HOME, velocity=(0, 0))
    expected = 10 + NUDGE * np.exp(-2 / FADE)
    assert cursor[0] == pytest.approx(expected, abs=0.01)
    assert f.error[0] == pytest.approx(-NUDGE * np.exp(-2 / FADE), abs=0.01)


def test_upward_nudges():
    f, _ = nudged(0.5, velocity=(0.0, -0.5))
    moved = DEFAULT_SPEED * 0.5 * (0.5 - FRAME)
    np.testing.assert_allclose(f.cursor, (10, 10 - moved), atol=0.01)


def test_the_correction_moves_with_the_gaze():
    f, t = nudged(0.5)
    cursor, _ = run(f, t, 0.5, z=(15.0, 12.0), velocity=(0, 0))
    offset = NUDGE * np.exp(-0.5 / FADE)
    np.testing.assert_allclose(cursor, (15 + offset, 12), atol=0.1)


def test_looking_far_away_drops_the_correction():
    f, t = nudged(0.5)
    far = (10 + RESET_DISTANCE + 5, 10.0)
    cursor, _ = run(f, t, 0.5, z=far, velocity=(0, 0))
    np.testing.assert_allclose(cursor, far, atol=0.05)
    np.testing.assert_allclose(f.error, (0, 0), atol=0.05)


def test_corrections_are_small():
    # Pushing on doesn't take the cursor further from the head and eyes
    f, t = nudged(2.0)
    assert f.cursor[0] == pytest.approx(10 + MAX_CORRECTION, abs=0.01)
    # Nor does the tracker moving while it's pushed (e.g. a head movement
    # that reads as a lean): beyond the limit, the cursor follows it
    cursor, t = run(f, t, 0.3, z=(10.0, 18.0), velocity=(0.1, 0.0))
    distance = np.linalg.norm(cursor - (10, 18))
    assert distance == pytest.approx(MAX_CORRECTION, abs=0.01)
    assert cursor[1] > 14


def test_steering_holds_against_slow_tracker_moves():
    # The eyes following the cursor as it's steered don't push it further
    f, t = nudged(0.5)
    start = f.cursor.copy()

    def following(s):
        return (10 + DEFAULT_SPEED * (s - t), 10.0)

    cursor, _ = run(f, t, 0.3, z=following, velocity=(1.0, 0.0))
    moved = cursor[0] - start[0]
    assert moved == pytest.approx(DEFAULT_SPEED * 0.3, abs=0.4)


def test_fast_tracker_moves_are_followed_while_steering():
    # Moving faster than steering does: looking elsewhere
    f, t = nudged(0.5)
    speed = 2 * MAX_STEERING_SPEED

    def turning(s):
        return (10.0, 10 + speed * (s - t))

    cursor, end = run(f, t, 0.2, z=turning, velocity=(0.1, 0.0))
    # It follows once the move is seen to be fast, within SPEED_WINDOW and a
    # frame or so
    lag = speed * (SPEED_WINDOW + 2 * FRAME)
    assert cursor[1] > turning(end - FRAME)[1] - lag
    pushed = NUDGE + DEFAULT_SPEED * 0.1 * (0.2 - FRAME)
    assert cursor[0] == pytest.approx(10 + pushed, abs=0.05)


def test_looking_far_away_while_steering_drops_the_correction():
    f, t = nudged(0.5)
    far = (10.0, 10 + RESET_DISTANCE + 5)
    cursor, t = run(f, t, 0.1, z=far, velocity=(0.1, 0.0))
    # Back on the tracker, plus what the joystick has pushed it since
    assert cursor[1] == pytest.approx(far[1], abs=0.05)
    assert 10 < cursor[0] < 10.2


def test_corrections_fade():
    f, t = nudged(0.5)
    cursor, _ = run(f, t, 3 * FADE, z=HOME, velocity=(0, 0), rate=5)
    assert cursor[0] - 10 == pytest.approx(NUDGE * np.exp(-3), abs=0.05)


def test_a_stale_velocity_stops_moving_the_cursor():
    f = AssistFilter()
    _, t = run(f, 0, 1, z=HOME)
    f.joystick(t * 1000, (1.0, 0.0), True)  # then no more joystick updates
    cursor, _ = run(f, t, 2, z=HOME)
    assert cursor[0] == pytest.approx(
        10 + DEFAULT_SPEED * STALE_AFTER, abs=0.3
    )


def test_speed():
    f = AssistFilter(speed=4)
    _, t = run(f, 0, 1, z=HOME, velocity=(0, 0))
    cursor, _ = run(f, t, 0.5, z=HOME, velocity=(1.0, 0.0))
    assert cursor[0] == pytest.approx(10 + 4 * (0.5 - FRAME), abs=0.01)


def test_assist_aggregator():
    agg = AssistAggregator()
    zero = (0.0, 0.0)

    def joystick(t, velocity):
        active = velocity != zero
        return agg.proc_joystick(
            Joystick(t, JoystickType.BODY, velocity, velocity, active)
        )

    face = FilteredPosition(1000, *[HOME, (0.1, 0.1)] * 4)
    assert joystick(1000, (1.0, 0.0)) == []  # no position yet
    assert agg.proc_position(face).mixed_pos == HOME

    # Pushed, the joystick's updates move the cursor too, and positions keep
    # the face's components
    for t in range(1033, 1500, 33):
        [pos] = joystick(t, (1.0, 0.0))
        agg.proc_position(dataclasses.replace(face, timestamp=t))
    assert pos.timestamp == t and pos.mixed_pos[0] > 13
    assert pos.head_pos == HOME

    # At rest again: its last step, then nothing; the nudge sticks
    [pos] = joystick(t + 33, zero)
    assert joystick(t + 66, zero) == []
    assisted = agg.proc_position(dataclasses.replace(face, timestamp=t + 66))
    assert assisted.mixed_pos[0] == pytest.approx(pos.mixed_pos[0], abs=0.05)
