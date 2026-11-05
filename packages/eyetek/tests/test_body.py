import numpy as np
import pytest

from eyetek.body import (
    DEFAULT_DEADZONE,
    DEFAULT_SENSITIVITY,
    FACE_FORWARD_DEG,
    FACE_LATERAL_DEG,
    HEAD_PIVOT,
    LANDMARK_SETS,
    MAX_VELOCITY,
    BodyJoystick,
    LeanTracker,
    OneEuroFilter,
    face_lean_features,
    lean_features,
)
from eyetek.inference import JoystickAggregator, _lean_messages
from eyetek.messages import (
    Joystick,
    JoystickType,
    LandmarkResultHeader,
    RawLean,
)


CAM = "ab" * 8


def pose(dx=0.0, scale=1.0):
    """
    Pose landmarks of someone sitting a little left of the image's center,
    shifted by dx and scaled about the image's center by `scale` (as coming
    closer to the camera does).
    """
    rng = np.random.default_rng(0)
    landmarks = np.zeros((33, 3), dtype=np.float32)
    landmarks[:, :2] = rng.uniform(-0.05, 0.05, size=(33, 2))
    landmarks[11:13, :2] = [[0.15, 0.25], [-0.15, 0.25]]  # shoulders
    landmarks[:, 0] += -0.1 + dx
    landmarks[:, :2] = landmarks[:, :2] * scale + 0.5
    return landmarks


@pytest.mark.parametrize("landmark_set", sorted(LANDMARK_SETS))
def test_lean_features(landmark_set):
    right, forward = lean_features(pose(), landmark_set)

    # Moving towards the image's left is the user leaning to their right
    moved_right, same_forward = lean_features(pose(dx=-0.02), landmark_set)
    assert moved_right > right
    assert same_forward == pytest.approx(forward)

    # Coming closer scales everything about the image's center: forward,
    # but not sideways
    closer_right, closer_forward = lean_features(pose(scale=1.1), landmark_set)
    assert closer_forward - forward == pytest.approx(
        np.log(1.1) * LANDMARK_SETS[landmark_set].forward_deg
    )
    assert closer_right == pytest.approx(right)


def test_lean_features_of_degenerate_points():
    landmarks = np.full((33, 3), 0.5, dtype=np.float32)
    assert lean_features(landmarks) is None
    assert lean_features(pose()) == lean_features(pose(), "head")


def rotation(axis, degrees):
    """A rotation about axis 0 (x), 1 (y) or 2 (z)."""
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    i, j = [k for k in range(3) if k != axis]
    r = np.eye(3)
    r[i, i] = r[j, j] = c
    r[i, j], r[j, i] = -s, s
    return r


def head_pose(x=0.0, z=-50.0, yaw=0.0, pitch=0.0, roll=0.0):
    """
    A facial transformation matrix: the head's pivot at (x, 0, z) cm in the
    camera's coordinates, turned, nodded and tilted about it (degrees).
    """
    transform = np.eye(4)
    transform[:3, :3] = (
        rotation(1, yaw) @ rotation(0, pitch) @ rotation(2, roll)
    )
    transform[:3, 3] = (x, 0, z) - transform[:3, :3] @ HEAD_PIVOT[:3]
    return transform.astype(np.float32)


def test_face_lean_features():
    right, forward = face_lean_features(head_pose())

    # Turning, nodding or tilting the head isn't leaning
    turned = face_lean_features(head_pose(yaw=20, pitch=-15, roll=10))
    assert turned == pytest.approx((right, forward), abs=1e-4)

    # Moving towards the image's left is the user leaning to their right;
    # coming closer is leaning forward
    moved_right, _ = face_lean_features(head_pose(x=-2))
    assert moved_right - right == pytest.approx(2 * FACE_LATERAL_DEG)
    _, closer = face_lean_features(head_pose(z=-48))
    assert closer - forward == pytest.approx(2 * FACE_FORWARD_DEG)

    assert face_lean_features(np.zeros((4, 4))) is None


def test_one_euro_filter():
    f = OneEuroFilter(min_cutoff=1.0, beta=0.0)
    np.testing.assert_array_equal(f(0.0, (1.0, 2.0)), (1.0, 2.0))
    np.testing.assert_allclose(f(0.1, (1.0, 2.0)), (1.0, 2.0))
    # A step is approached gradually
    halfway = f(0.2, (2.0, 2.0))
    assert 1.0 < halfway[0] < 2.0
    # Repeated or older times keep the output
    np.testing.assert_array_equal(f(0.2, (9.0, 9.0)), halfway)
    for i in range(3, 100):
        out = f(i / 10, (2.0, 2.0))
    np.testing.assert_allclose(out, (2.0, 2.0), atol=1e-3)


def test_one_euro_filter_follows_fast_moves_closer():
    def lag(beta):
        f = OneEuroFilter(min_cutoff=1.0, beta=beta)
        for i in range(31):
            out = f(i / 30, (i / 30 * 30.0,))  # 30 per second
        return 30.0 - out[0]

    assert lag(0.1) < lag(0.0) / 2


def feed(target, features, start, seconds, rate=30, camera=CAM):
    """
    Feed constant features for `seconds` at `rate` Hz, from `start` (s), to
    a LeanTracker or BodyJoystick. Returns its last output and the time.
    """
    out = None
    for i in range(round(seconds * rate)):
        t = start + i / rate
        if isinstance(target, LeanTracker):
            out = target.update(t, features)
        else:
            out = target.update(camera, t * 1000, features)
    return out, start + seconds


def test_lean_is_relative_to_the_resting_posture():
    tracker = LeanTracker()
    lean, t = feed(tracker, (3.0, -1.0), 0, 30)
    np.testing.assert_allclose(lean, (0, 0), atol=1e-6)
    # A brief lean reads as a lean, once smoothed
    lean, t = feed(tracker, (8.0, 1.0), t, 2)
    np.testing.assert_allclose(lean, (5.0, 2.0), atol=0.05)
    np.testing.assert_allclose(tracker.center, (3.0, -1.0))


def test_a_prolonged_lean_becomes_the_resting_posture():
    tracker = LeanTracker(window=10)
    _, t = feed(tracker, (0.0, 0.0), 0, 10)
    lean, t = feed(tracker, (8.0, 0.0), t, 4)
    assert lean[0] > 7.5  # still a lean
    lean, t = feed(tracker, (8.0, 0.0), t, 2)  # held for over half the window
    np.testing.assert_allclose(lean, (0, 0), atol=0.05)


def test_the_resting_posture_starts_over_after_an_absence():
    tracker = LeanTracker()
    _, t = feed(tracker, (0.0, 0.0), 0, 30)
    lean, _ = feed(tracker, (6.0, 0.0), t + 10, 1)  # back, sitting elsewhere
    np.testing.assert_allclose(lean, (0, 0), atol=1e-6)
    tracker.recenter()
    assert tracker.center is None


def test_invalid_features_are_skipped():
    tracker = LeanTracker()
    assert tracker.update(0, (np.nan, 0.0)) is None
    assert tracker.center is None


def rested_joystick(**kwargs):
    joystick = BodyJoystick(**kwargs)
    _, t = feed(joystick, (0.0, 0.0), 0, 30)
    return joystick, t


def test_dead_zone():
    joystick, t = rested_joystick()
    inside = DEFAULT_DEADZONE * 0.8
    state, t = feed(joystick, (inside, 0.0), t, 2)
    assert not state.active
    np.testing.assert_array_equal(state.velocity, (0, 0))

    # Beyond it, velocity grows from zero at its edge
    state, t = feed(joystick, (DEFAULT_DEADZONE + 5, 0.0), t, 2)
    assert state.active
    np.testing.assert_allclose(
        state.velocity, (DEFAULT_SENSITIVITY * 5, 0), atol=0.01
    )


def test_directions():
    lean = DEFAULT_DEADZONE + 5
    joystick, t = rested_joystick()
    state, _ = feed(joystick, (lean, 0.0), t, 2)
    assert state.velocity[0] > 0  # leaning right: right

    joystick, t = rested_joystick()
    state, _ = feed(joystick, (0.0, lean), t, 2)
    assert state.velocity[1] < 0 and state.lean[1] < 0  # forward: up

    joystick, t = rested_joystick(invert_y=True)
    state, _ = feed(joystick, (0.0, lean), t, 2)
    assert state.velocity[1] > 0  # forward: down, inverted


def test_settings_and_limits():
    joystick, t = rested_joystick(sensitivity=0.5, deadzone=1)
    state, t = feed(joystick, (3.0, 0.0), t, 2)
    np.testing.assert_allclose(state.velocity, (1.0, 0), atol=0.01)
    state, t = feed(joystick, (40.0, 0.0), t, 2)
    assert np.linalg.norm(state.velocity) == pytest.approx(MAX_VELOCITY)

    # Changing the settings keeps the resting posture
    joystick.configure(sensitivity=0.1, deadzone=50)
    state, t = feed(joystick, (40.0, 0.0), t, 0.1)
    assert not state.active


def test_cameras_are_averaged_while_recent():
    joystick = BodyJoystick(deadzone=0)
    for i in range(30 * 30):
        t = i / 30 * 1000
        joystick.update("a", t, (0.0, 0.0))
        joystick.update("b", t, (0.0, 0.0))
    t = 30 * 1000
    for i in range(60):
        joystick.update("a", t + i * 33, (0.0, 0.0))
        state = joystick.update("b", t + i * 33, (10.0, 0.0))
    assert state.lean[0] == pytest.approx(5.0, abs=0.05)

    # Camera "a" stopped seeing anyone: only "b" counts
    state, _ = feed(joystick, (10.0, 0.0), t / 1000 + 3, 1, camera="b")
    assert state.lean[0] == pytest.approx(10.0, abs=0.05)


def test_lean_messages_come_from_face_or_pose_results():
    face = LandmarkResultHeader(CAM, 1, "shm", 0, 10, 1)
    body = LandmarkResultHeader(CAM, 2, "shm", 0, 10, 2)
    inputs = [(face, (None, None, head_pose())), (body, (pose(), None))]
    [msg] = _lean_messages(inputs, "head")
    assert isinstance(msg, RawLean)
    assert (msg.camera, msg.timestamp) == (CAM, 2)
    assert (msg.right, msg.forward) == pytest.approx(lean_features(pose()))

    [msg] = _lean_messages(inputs, "face")
    assert (msg.camera, msg.timestamp) == (CAM, 1)
    expected = face_lean_features(head_pose())
    assert (msg.right, msg.forward) == pytest.approx(expected)


def test_joystick_aggregator():
    agg = JoystickAggregator(deadzone=0)
    zero = (0.0, 0.0)
    [joystick] = agg(RawLean(CAM, 1000, 0.0, 0.0))
    assert joystick == Joystick(1000, JoystickType.BODY, zero, zero, False)

    # Rest, then lean
    for t in range(1033, 31000, 33):
        agg(RawLean(CAM, t, 0.0, 0.0))
    for t in range(31000, 33000, 33):
        [joystick] = agg(RawLean(CAM, t, 5.0, 0.0))
    assert joystick.timestamp == t
    assert joystick.active and joystick.velocity[0] > 0
    assert joystick.angle == pytest.approx((5.0, 0.0), abs=0.05)

    # Without frames, one message at rest
    assert agg.idle(t + 100) is None
    idle = agg.idle(t + 1000)
    assert idle == Joystick(t + 1000, JoystickType.BODY, zero, zero, False)
    assert agg.idle(t + 2000) is None

    # Invalid features: nothing
    assert agg(RawLean(CAM, t + 3000, float("nan"), 0.0)) == []


def test_joystick_aggregator_rests_on_stopping():
    agg = JoystickAggregator(deadzone=0)
    zero = (0.0, 0.0)
    assert agg.stop(1000) is None  # nothing yet
    for t in range(1000, 31000, 33):
        agg(RawLean(CAM, t, 0.0, 0.0))
    assert agg.stop(t) is None  # at rest already
    for t in range(31000, 33000, 33):
        [joystick] = agg(RawLean(CAM, t, 5.0, 0.0))
    assert joystick.active

    # Tracking stops while it moves: one message at rest, however recent
    # its last frame
    rest = agg.stop(t + 1)
    assert rest == Joystick(t + 1, JoystickType.BODY, zero, zero, False)
    assert agg.stop(t + 2) is None
    assert agg.idle(t + 1000) is None
