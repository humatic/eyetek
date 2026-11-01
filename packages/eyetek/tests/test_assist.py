import numpy as np
import pytest

from eyetek.assist import (
    DEFAULT_SPEED,
    ESCAPE,
    FADE,
    MAX_CORRECTION,
    MIN_HOLD,
    RESET_DISTANCE,
    SETTLE,
    STALE_AFTER,
    AssistFilter,
)
from eyetek.body import DEFAULT_DEADZONE, DEFAULT_SENSITIVITY
from eyetek.inference import AssistAggregator
from eyetek.messages import FilteredPosition, Joystick, JoystickType


HOME = (10.0, 10.0)
FRAME = 1 / 30
LEAN = (DEFAULT_DEADZONE + 2, 0.0)  # leaning right, beyond the dead zone
# How far (cm) the head and eyes' position moves per degree of lean
CROSSTALK = 1.5


def velocity_of(lean, deadzone=DEFAULT_DEADZONE):
    """The body joystick's velocity for a lean (see body.py)."""
    lean = np.asarray(lean, dtype=float)
    size = np.linalg.norm(lean)
    if size <= deadzone:
        return np.zeros(2)
    return lean * (DEFAULT_SENSITIVITY * (size - deadzone) / size)


def run(f, start, seconds, gaze=HOME, lean=(0.0, 0.0), rate=30):
    """
    Feed the filter for `seconds` from `start` (s) at `rate` Hz, each frame
    as the pipeline does: the head and eyes' position (where the user looks,
    moved by the lean), then the joystick (unless lean is None). Either may
    be a function of time. Returns the cursor at each frame (frames x 2) and
    the end time.
    """
    cursors = []
    for i in range(round(seconds * rate)):
        t = start + i / rate
        g = np.asarray(gaze(t) if callable(gaze) else gaze, dtype=float)
        x = lean(t) if callable(lean) else lean
        moved = g if x is None else g + CROSSTALK * np.asarray(x)
        cursors.append(f.position(t * 1000, moved))
        if x is not None:
            f.joystick(t * 1000, x, velocity_of(x))
    return np.array(cursors), start + seconds


def nudged(seconds=0.5, lean=LEAN):
    """
    A filter at rest at HOME, then leaning for `seconds`, then back at rest
    and settled. Returns it, the time, and how far the lean moved the cursor.
    """
    f = AssistFilter()
    _, t = run(f, 0, 1)
    _, t = run(f, t, seconds, lean=lean)
    _, t = run(f, t, SETTLE + 0.1)
    nudge = DEFAULT_SPEED * velocity_of(lean) * seconds
    return f, t, nudge


def test_follows_the_head_and_eyes_at_rest():
    f = AssistFilter()
    assert f.joystick(0, (0.0, 0.0), (0.0, 0.0)) is None  # no position yet
    cursors, t = run(f, 0, 1)
    np.testing.assert_allclose(cursors[-1], HOME)

    def moving(t):
        return (10 + 10 * (t - 1), 10.0)

    cursors, t = run(f, t, 1, gaze=moving)
    np.testing.assert_allclose(cursors[-1], moving(t - FRAME))


def test_small_leans_dont_hold():
    # Swaying within the dead zone: the cursor follows the head and eyes,
    # which move with it
    f = AssistFilter()
    _, t = run(f, 0, 1)
    sway = (0.9 * DEFAULT_DEADZONE, 0.0)
    cursors, _ = run(f, t, 1, lean=sway)
    assert f.state == "following"
    assert cursors[-1][0] == pytest.approx(10 + CROSSTALK * sway[0])


def test_a_lean_nudges_the_cursor_and_the_nudge_sticks():
    f = AssistFilter()
    _, t = run(f, 0, 1)
    # Leaning, the cursor moves with the joystick alone, though the head and
    # eyes' position moves with the lean, much further
    cursors, t = run(f, t, 0.5, lean=LEAN)
    assert f.state == "holding"
    nudge = DEFAULT_SPEED * velocity_of(LEAN)
    np.testing.assert_allclose(cursors[-1], HOME + nudge * (0.5 - FRAME))

    # Back at rest, it stays while the head and eyes settle, then follows
    # them with the nudge, which fades slowly
    cursors, t = run(f, t, SETTLE + 0.1)
    assert f.state == "following"
    expected = HOME + nudge * 0.5
    np.testing.assert_allclose(cursors, [expected] * len(cursors), atol=0.01)
    cursors, _ = run(f, t, 2)
    expected = HOME + nudge * 0.5 * np.exp(-2 / FADE)
    np.testing.assert_allclose(cursors[-1], expected, atol=0.01)


def test_the_hold_starts_from_before_the_lean():
    # As a lean grows, the head and eyes move with it before it's beyond the
    # dead zone; the cursor goes back to where it was at rest
    f = AssistFilter()
    _, t = run(f, 0, 1)
    start = t

    def lean(s):
        return (min(1, (s - start) / 0.4) * LEAN[0], 0.0)

    cursors, t = run(f, t, 0.5, lean=lean)
    assert f.state == "holding"
    leans = [lean(start + i * FRAME)[0] for i in range(len(cursors))]
    rest = max(i for i, x in enumerate(leans) if x <= f.release_angle)
    held = min(i for i, x in enumerate(leans) if x > f.hold_angle)
    assert cursors[held][0] > cursors[rest][0] + 1  # moved with the lean
    steps = [velocity_of((x, 0))[0] for x in leans[:-1]]
    moved = DEFAULT_SPEED * FRAME * sum(steps)
    assert cursors[-1][0] == pytest.approx(cursors[rest][0] + moved)


def test_looking_far_away_while_holding_ends_the_hold():
    f = AssistFilter()
    _, t = run(f, 0, 1)
    _, t = run(f, t, 0.5, lean=LEAN)
    far = (10.0, 10 + ESCAPE + 5)
    cursors, t = run(f, t, 0.5, gaze=far, lean=LEAN)
    assert f.state == "following"
    # It follows the head and eyes, and the lean doesn't hold it again until
    # it's been back at rest
    moved = far + CROSSTALK * np.array(LEAN)
    np.testing.assert_allclose(cursors[-1], moved)
    _, t = run(f, t, 0.2, gaze=far)
    _, t = run(f, t, 0.2, gaze=far, lean=LEAN)
    assert f.state == "holding"


def test_the_correction_moves_with_the_gaze():
    f, t, nudge = nudged()
    cursors, _ = run(f, t, 0.5, gaze=(15.0, 12.0))
    offset = nudge * np.exp(-(0.5 + SETTLE + 0.1) / FADE)
    np.testing.assert_allclose(cursors[-1], (15, 12) + offset, atol=0.1)


def test_looking_far_away_drops_the_correction():
    f, t, _ = nudged()
    far = (10 + RESET_DISTANCE + 5, 10.0)
    cursors, _ = run(f, t, 0.5, gaze=far)
    np.testing.assert_allclose(cursors[-1], far)
    np.testing.assert_allclose(f.correction, (0, 0))


def test_corrections_are_small():
    # Steering far: back at rest, the cursor moves towards the head and eyes
    # until it's within MAX_CORRECTION of them
    f, t, nudge = nudged(4.0)
    assert np.linalg.norm(nudge) > MAX_CORRECTION
    assert f.cursor[0] == pytest.approx(10 + MAX_CORRECTION, abs=0.05)


def test_corrections_fade():
    f, t, nudge = nudged()
    cursors, _ = run(f, t, 3 * FADE, rate=5)
    expected = nudge[0] * np.exp(-3 - (SETTLE + 0.1) / FADE)
    assert cursors[-1][0] - 10 == pytest.approx(expected, abs=0.05)


def test_without_the_joystick_the_hold_ends():
    # E.g. the face is lost: the last velocity holds until it's stale, and
    # then the cursor settles and follows the head and eyes again
    f = AssistFilter()
    _, t = run(f, 0, 1)
    _, t = run(f, t, 0.5, lean=LEAN)
    stopped = f.cursor.copy()
    cursors, _ = run(f, t, STALE_AFTER + SETTLE + 0.2, lean=None)
    assert f.state == "following"
    moved = DEFAULT_SPEED * velocity_of(LEAN) * STALE_AFTER
    np.testing.assert_allclose(cursors[-1], stopped + moved, atol=0.4)


def test_speed():
    f = AssistFilter(speed=4)
    _, t = run(f, 0, 1)
    cursors, _ = run(f, t, 0.5, lean=LEAN)
    moved = 4 * velocity_of(LEAN)[0] * (0.5 - FRAME)
    assert cursors[-1][0] == pytest.approx(10 + moved)


def test_the_hold_follows_the_dead_zone():
    f = AssistFilter(deadzone=10)
    _, t = run(f, 0, 1)
    run(f, t, 0.5, lean=(8.0, 0.0))
    assert f.state == "following"
    assert AssistFilter(deadzone=0).hold_angle == MIN_HOLD


def test_assist_aggregator():
    agg = AssistAggregator()
    zero = (0.0, 0.0)

    def joystick(t, lean):
        velocity = tuple(velocity_of(lean))
        active = velocity != zero
        return agg.proc_joystick(
            Joystick(t, JoystickType.BODY, lean, velocity, active)
        )

    def face(t, xy=HOME):
        return FilteredPosition(t, *[xy, (0.1, 0.1)] * 4)

    assert joystick(1000, LEAN) == []  # no position yet
    assert agg.proc_position(face(1000)).mixed_pos == HOME
    assert joystick(1000, zero) == []  # nothing moved

    # Leaning, the cursor moves with the joystick (at each position, and at
    # the joystick's updates when they move it), and positions keep the
    # face's components
    moved = (HOME[0] + CROSSTALK * LEAN[0], HOME[1])
    agg.proc_position(face(1033, moved))
    [pos] = joystick(1033, LEAN)  # the hold: back to before the lean
    assert pos.mixed_pos == HOME and pos.head_pos == moved
    for t in range(1066, 1500, 33):
        pos = agg.proc_position(face(t, moved))
        assert joystick(t, LEAN) == []
    assert 10 < pos.mixed_pos[0] < moved[0]

    # At rest again: its last step, then the nudge sticks
    for s in range(t + 33, t + 1000, 33):
        assisted = agg.proc_position(face(s))
        joystick(s, zero)
    step = DEFAULT_SPEED * velocity_of(LEAN)[0] * 0.033
    expected = pos.mixed_pos[0] + step
    assert assisted.mixed_pos[0] == pytest.approx(expected, abs=0.05)
