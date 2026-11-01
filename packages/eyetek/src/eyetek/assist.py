"""
Body assist: the body joystick nudges the position from the head and eyes,
and the nudge sticks.

The head and eyes say roughly where the user looks, give or take an error
that changes slowly across the screen; leaning steers the cursor onto the
exact spot. A small Kalman filter does it, along x and y independently,
with two states: the cursor `p`, where the user wants to point, and the
tracker's error `b` there, so that the tracker reads `z = p + b`. Between
positions, the joystick moves the cursor away from where the tracker reads,
which doesn't see the joystick:

    p += speed * velocity * dt
    b -= speed * velocity * dt

Each position updates both. The positions come smoothed already (by the
jitter filter), so the filter takes them as precise: their variance mostly
says how fast they move, and trusting fast moves less would make the cursor
lag them. Which state takes a difference depends on the joystick:

- At rest, the cursor is free and the error holds: the cursor follows the
  head and eyes, keeping the correction.
- Pushed, the cursor holds (but for the joystick) and the error is free:
  the user is looking at the spot and steering, so where the tracker
  disagrees, that's the tracker's error. The nudge sticks rather than being
  pulled back.

A correction is only for small errors: it's at most a few cm, beyond which
the cursor follows the head and eyes even while steering. It fades over
half a minute, and is dropped once the tracker moves far from where it
began, since the error is different elsewhere. That also drops what a head
movement that reads as a lean (a tilt, a turn) would leave.
"""

import math

from collections import deque

import numpy as np


# The cursor's speed (cm/s) at velocity 1
DEFAULT_SPEED = 10.0

# Process noise (cm^2 per second) of a state that's free to move, and of one
# that holds
FREE = 400.0
HELD = 0.01

# A correction (the cursor's distance from the head and eyes' position) is
# at most this (cm)
MAX_CORRECTION = 6.0

# A correction fades with this time constant (s), and is dropped when the
# tracker moves this far (cm) from where it began
FADE = 30.0
RESET_DISTANCE = 10.0

# A joystick velocity holds this long (s) without a new one
STALE_AFTER = 0.5

# Steering is for fine adjustments: while the tracker moves faster than this
# (cm/s), over at least SPEED_WINDOW (s), the user is looking elsewhere, and
# the cursor follows it
MAX_STEERING_SPEED = 20.0
SPEED_WINDOW = 0.05

# The positions' variance (cm^2)
VARIANCE = 0.1


class AssistFilter:
    """
    The cursor, from the head and eyes' positions and a joystick's velocity
    (x right, y down), in cm from the screen's top-left corner. Timestamps
    are in ms.
    """

    def __init__(self, speed=None):
        self.speed = float(DEFAULT_SPEED if speed is None else speed)
        self.cursor = None  # p, per axis
        self.error = np.zeros(2)  # b, per axis
        # Per axis: the variances of p and b, and their covariance (set by
        # the first position)
        self._var_p = self._var_b = self._cov = None
        self._t = None  # time (s) the state is at
        self._velocity = np.zeros(2)
        self._active = False
        self._pushed = None  # time (s) of the latest joystick update
        self._anchor = None  # where the tracker read when correcting began
        self._recent = deque()  # recent positions: (time, xy)

    def position(self, timestamp, xy):
        """A position from the head and eyes; returns the cursor."""
        t = timestamp / 1000
        z = np.asarray(xy, dtype=float)
        fast = self._tracker_moves_fast(t, z)
        if self.cursor is None:
            self._t = t
            self._drop_correction(z)
            return self.cursor.copy()
        steering = self._steering(t)
        self._predict(t, steering and not fast)

        # A correction belongs where it began: drop it once the tracker
        # reads far from there (looking elsewhere, even while steering)
        anchor = self._anchor
        if anchor is not None and np.linalg.norm(z - anchor) > RESET_DISTANCE:
            self._drop_correction(z)
        if steering and self._anchor is None:
            self._anchor = z

        if fast:
            # Looking elsewhere: the cursor follows, keeping its correction
            self.cursor = z - self.error
            self._var_p = np.full(2, VARIANCE)
            self._cov = np.zeros(2)
        else:
            self._update(z)
        self._limit_correction()
        return self.cursor.copy()

    def _update(self, z):
        """The Kalman update with a position, which measures p + b."""
        innovation = z - self.cursor - self.error
        s = self._var_p + 2 * self._cov + self._var_b + VARIANCE
        k_p = (self._var_p + self._cov) / s
        k_b = (self._cov + self._var_b) / s
        self.cursor += k_p * innovation
        self.error += k_b * innovation
        var_p, cov, var_b = self._var_p, self._cov, self._var_b
        self._var_p = var_p - k_p * (var_p + cov)
        self._cov = cov - k_p * (cov + var_b)
        self._var_b = var_b - k_b * (cov + var_b)

    def _tracker_moves_fast(self, t, z):
        """
        Whether the tracker moved faster than MAX_STEERING_SPEED since the
        last position at least SPEED_WINDOW before this one (or the oldest).
        """
        recent = self._recent
        recent.append((t, z))
        while len(recent) > 2 and t - recent[1][0] >= SPEED_WINDOW:
            recent.popleft()
        t0, z0 = recent[0]
        if t <= t0:
            return False
        return np.linalg.norm(z - z0) > MAX_STEERING_SPEED * (t - t0)

    def joystick(self, timestamp, velocity, active):
        """
        Update with the joystick's velocity; returns the cursor, or None
        before the first position.
        """
        if self.cursor is None:
            return None
        t = timestamp / 1000
        self._predict(t, bool(active))
        self._velocity = np.asarray(velocity, dtype=float)
        self._active = bool(active)
        self._pushed = t
        return self.cursor.copy()

    def _steering(self, t):
        return self._active and t - self._pushed <= STALE_AFTER

    def _drop_correction(self, z):
        """The cursor goes back to where the tracker reads, z."""
        self.cursor = z.copy()
        self.error = np.zeros(2)
        self._var_p = np.full(2, VARIANCE)
        self._var_b = np.zeros(2)
        self._cov = np.zeros(2)
        self._anchor = None

    def _limit_correction(self):
        """
        Keep the correction within MAX_CORRECTION: beyond it, the cursor
        moves with the tracker's reading (which stays p + b).
        """
        size = float(np.linalg.norm(self.error))
        if size > MAX_CORRECTION:
            excess = self.error * (1 - MAX_CORRECTION / size)
            self.error -= excess
            self.cursor += excess

    def _predict(self, t, steering):
        """
        Move the state to time t (s). The joystick moves the cursor from the
        tracker's reading at its last velocity; the noise is that of whether
        it's steering now, so that once it stops, the next difference (e.g.
        looking elsewhere) goes to the cursor.
        """
        dt = t - self._t
        if dt <= 0:  # repeated or out of order
            return

        # The joystick's velocity holds until it's stale
        if self._pushed is not None:
            moving = min(t, self._pushed + STALE_AFTER) - self._t
            if moving > 0:
                step = self.speed * self._velocity * moving
                self.cursor += step
                self.error -= step
                self._limit_correction()

        q_p, q_b = (HELD, FREE) if steering else (FREE, HELD)
        fade = math.exp(-dt / FADE)
        self.error *= fade
        self._var_p = self._var_p + q_p * dt
        self._cov = self._cov * fade
        self._var_b = self._var_b * fade**2 + q_b * dt
        self._t = t
