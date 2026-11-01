"""
Body joystick: a continuous velocity (x right, y down) from how the user
leans. It needs no calibration: the camera's view already says which way is
which.

Per frame (in the inference worker), two features: how far the user leans
right, and forward, in roughly degrees. By default they come from the head's
pose that the face landmarker estimates (`face_lean_features`): where the
head pivots on the neck, which a lean moves but turning, nodding or tilting
the head hardly does. Or from a set of pose landmarks (`lean_features`): where
they are left to right, and how big they look. Size is the log of their
spread about their centroid (their RMS distance from it), which grows as the
user leans towards the camera. Position is the centroid's offset from the
image's center in units of that spread, so that it doesn't change with
distance. Either way, they're scaled to degrees from nominal body proportions.

The rest happens in the filter (BodyJoystick). The center is the user's
resting posture: the median of a long window of features, so that it
follows the posture as it shifts, and a lean held long enough becomes the
new resting posture (as with SignalNet's Mote joystick). The lean is the
features' offset from the center, smoothed with a One Euro filter. With
several cameras, the joystick takes the mean of their latest leans. Then, in
screen axes (leaning forward pushes up, unless the y axis is inverted):

    velocity = sensitivity * lean beyond the dead zone

The velocity has no units: clients pick the cursor's speed and integrate it
into the cursor's position (joystick events, in the Body tracking mode).
"""

import math

from collections import deque
from typing import Literal, NamedTuple

import numpy as np


# Velocity per degree of lean beyond the dead zone (1.0 at 10 degrees beyond)
DEFAULT_SENSITIVITY = 0.1

# Degrees of lean from the resting posture that don't move the joystick
DEFAULT_DEADZONE = 3.0

# What measures the lean: the head's pose from the face landmarker ("face"),
# or a set of pose landmarks (see LANDMARK_SETS)
DEFAULT_LANDMARKS = "face"

# The center is the median of the last CENTER_WINDOW seconds of features,
# taken at CENTER_RATE (Hz)
CENTER_WINDOW = 60.0
CENTER_RATE = 5.0

# After this many seconds without features (e.g. the user stepped away), the
# center starts over: the user may come back sitting differently
RESET_AFTER = 5.0

# A camera's lean counts for this many seconds; with none left, the joystick
# is idle
STALE_AFTER = 0.5

# One Euro filter on the lean (degrees): cutoff (Hz) at rest, and its rise per
# degree per second of movement
SMOOTHING = dict(min_cutoff=1.0, beta=0.1, d_cutoff=1.0)

# Velocity's limit, so that a glitch in the landmarks can't fling the cursor
MAX_VELOCITY = 2.0

# MediaPipe pose landmarks: 0 nose, 1-6 eyes (inner, center, outer; left
# then right), 7-8 ears, 9-10 mouth corners, 11-12 shoulders
HEAD_POINTS = tuple(range(11))
SHOULDER_POINTS = (11, 12)

# Spreads below this (in image units) are degenerate
MIN_SPREAD = 1e-4


class LandmarkSet(NamedTuple):
    points: tuple  # landmark indices
    # Degrees of lean per unit of change: sideways per spread of the points,
    # forward per unit of log size
    lateral_deg: float
    forward_deg: float


def _landmark_set(points, spread_cm, height_cm, distance_cm=60):
    """
    A LandmarkSet from nominal proportions, in cm: the points' spread, their
    height above the hips (which a seated lean pivots about), and their
    distance from the camera. For small leans, moving one spread sideways
    is spread / height radians; growing by a unit of log size is moving
    about `distance` closer, distance / height radians.
    """
    return LandmarkSet(
        tuple(points),
        math.degrees(spread_cm / height_cm),
        math.degrees(distance_cm / height_cm),
    )


# Approximate, for a seated adult at a webcam
LANDMARK_SETS = {
    "head": _landmark_set(HEAD_POINTS, 4.8, 70),
    "head_shoulders": _landmark_set(HEAD_POINTS + SHOULDER_POINTS, 12.7, 66),
    "shoulders": _landmark_set(SHOULDER_POINTS, 18, 50, distance_cm=70),
}

LandmarkSetId = Literal["face", "head", "head_shoulders", "shoulders"]
assert set(LandmarkSetId.__args__) == {"face", *LANDMARK_SETS}

# The point the head pivots about on the neck, in the face landmarker's
# canonical face coordinates (cm; the eyes are at y 2.6, z 3.8): the point
# that moved least in recordings of head turns, nods and tilts
HEAD_PIVOT = np.array([0.0, -9.0, -5.5, 1.0])

# Degrees of lean per cm the pivot moves: sideways, for a pivot about 70 cm
# above the hips (which a seated lean pivots about); forward, more, since the
# face landmarker's depth changes less than its sideways moves for the same
# lean (matched to the head's pose landmarks on the same recordings)
FACE_LATERAL_DEG = math.degrees(1 / 70)
FACE_FORWARD_DEG = 1.5 * FACE_LATERAL_DEG


def face_lean_features(transform):
    """
    One frame's lean features from the face landmarker's facial
    transformation matrix (4 x 4: from canonical face coordinates to the
    camera's, in cm, with x right in the image and the camera looking down
    -z), in degrees: right (the user's right) and forward. Only their changes
    mean anything. None if the matrix is degenerate.
    """
    x, _, z, w = np.asarray(transform, dtype=float) @ HEAD_PIVOT
    if not (math.isfinite(x) and math.isfinite(z) and w == 1):
        return None
    return -x * FACE_LATERAL_DEG, z * FACE_FORWARD_DEG


def lean_features(landmarks, landmark_set="head"):
    """
    One frame's lean features from its pose landmarks (33 x 3, in image
    units), in degrees: right (the user's right, so the image's left; the
    camera doesn't mirror) and forward. Only their changes mean anything.
    None if the points are degenerate.
    """
    src = LANDMARK_SETS[landmark_set]
    points = np.asarray(landmarks, dtype=float)[list(src.points), :2]
    centroid = points.mean(axis=0)
    spread = math.sqrt(np.mean(np.sum((points - centroid) ** 2, axis=1)))
    if not (math.isfinite(spread) and spread > MIN_SPREAD):
        return None
    position = (centroid[0] - 0.5) / spread
    return -position * src.lateral_deg, math.log(spread) * src.forward_deg


class OneEuroFilter:
    """
    One Euro filter (Casiez et al., 2012): a low-pass filter whose cutoff
    rises with speed, so that it removes jitter at rest with little lag when
    moving. Filters vectors; times in seconds.
    """

    def __init__(self, min_cutoff=1.0, beta=0.0, d_cutoff=1.0):
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self.reset()

    def reset(self):
        self._x = None
        self._dx = None
        self._t = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, t, x):
        x = np.asarray(x, dtype=float)
        if self._x is None:
            self._x, self._dx, self._t = x.copy(), np.zeros_like(x), t
            return x.copy()
        dt = t - self._t
        if dt <= 0:  # repeated or out of order: keep the output
            return self._x.copy()
        dx = (x - self._x) / dt
        self._dx += self._alpha(self.d_cutoff, dt) * (dx - self._dx)
        cutoff = self.min_cutoff + self.beta * float(np.linalg.norm(self._dx))
        self._x += self._alpha(cutoff, dt) * (x - self._x)
        self._t = t
        return self._x.copy()


class LeanTracker:
    """One camera's lean (degrees right and forward) from its features."""

    def __init__(self, window=CENTER_WINDOW):
        self._window = deque(maxlen=max(1, round(window * CENTER_RATE)))
        self._filter = OneEuroFilter(**SMOOTHING)
        self._last = None  # time of the last features
        self.recenter()

    def recenter(self):
        """Forget the center; it restarts from the next features."""
        self._window.clear()
        self._filter.reset()
        self._sampled = None  # time of the window's last sample
        self.center = None

    def update(self, t, features):
        """Add one frame's features at time t (s); returns the lean."""
        f = np.asarray(features, dtype=float)
        if not np.all(np.isfinite(f)):
            return None
        if self._last is not None and t - self._last > RESET_AFTER:
            self.recenter()
        self._last = t

        # Center: median of a long window of samples (robust to the leans
        # that drive the joystick, until one is held for half the window)
        if self._sampled is None or t - self._sampled >= 1 / CENTER_RATE:
            self._window.append(f)
            self._sampled = t
            self.center = np.median(np.asarray(self._window), axis=0)

        return self._filter(t, f - self.center)


class JoystickState(NamedTuple):
    lean: np.ndarray  # degrees from the resting posture, in screen axes
    velocity: np.ndarray  # vx, vy
    active: bool  # outside the dead zone


IDLE = JoystickState(np.zeros(2), np.zeros(2), False)


class BodyJoystick:
    """Joystick velocity from the lean features of one or more cameras."""

    def __init__(self, sensitivity=None, deadzone=None, invert_y=False):
        self._trackers = {}  # camera: LeanTracker
        self._leans = {}  # camera: (time, lean)
        self.configure(sensitivity, deadzone, invert_y)

    def configure(self, sensitivity=None, deadzone=None, invert_y=False):
        """Change the settings (None = default); the centers are kept."""
        self.sensitivity = float(
            DEFAULT_SENSITIVITY if sensitivity is None else sensitivity
        )
        self.deadzone = float(
            DEFAULT_DEADZONE if deadzone is None else deadzone
        )
        self.invert_y = bool(invert_y)

    def recenter(self):
        """Forget the resting posture; it restarts from the next frames."""
        for tracker in self._trackers.values():
            tracker.recenter()

    def update(self, camera, timestamp, features):
        """
        Add a camera's features (timestamp in ms); returns a JoystickState,
        or None if the features are invalid.
        """
        t = timestamp / 1000
        tracker = self._trackers.get(camera)
        if tracker is None:
            tracker = self._trackers[camera] = LeanTracker()
        lean = tracker.update(t, features)
        if lean is None:
            return None
        self._leans[camera] = (t, lean)

        # The cameras' latest leans, if recent
        recent = [
            v for s, v in self._leans.values() if abs(t - s) <= STALE_AFTER
        ]
        right, forward = np.mean(recent, axis=0)
        lean = np.array([right, forward if self.invert_y else -forward])

        # Dead zone: velocity starts from its edge
        magnitude = float(np.linalg.norm(lean))
        active = magnitude > self.deadzone
        if active:
            speed = self.sensitivity * (magnitude - self.deadzone)
            velocity = lean * (min(speed, MAX_VELOCITY) / magnitude)
        else:
            velocity = np.zeros(2)

        return JoystickState(lean, velocity, active)
