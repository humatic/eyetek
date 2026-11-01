"""
Body assist: leaning nudges the cursor from where the head and eyes put it,
and the nudge sticks.

The head and eyes say roughly where the user looks, give or take an error
that changes slowly across the screen; leaning steers the cursor onto the
exact spot. But leaning moves the head, and with it where the head and eyes
put the cursor, often by more than the nudge. So while the user leans, the
cursor takes no notice of them:

- Following (at rest): the cursor is where the head and eyes put it, plus a
  correction (the latest nudge).
- Holding (leaning beyond the dead zone): only the joystick moves the
  cursor. The hold starts from where the cursor was before the lean began,
  since the head and eyes have moved with the lean by the time it's beyond
  the dead zone.
- Settling (back within half the dead zone): the cursor stays a moment,
  while the head and eyes come back. Then it follows them again, and the
  correction is how far it is from where they put it: their error at that
  spot.

If the head and eyes move very far during a hold, further than a lean moves
them, the user is looking elsewhere: the cursor follows them again, and the
joystick doesn't hold it until the lean is back at rest.

The correction is only for small errors: it's at most a few cm (beyond, the
cursor moves towards the head and eyes). It fades over half a minute, and is
dropped once the head and eyes move far from where it was made, since their
error is different elsewhere.
"""

import math

import numpy as np

from .body import DEFAULT_DEADZONE


# The cursor's speed (cm/s) at velocity 1
DEFAULT_SPEED = 10.0

# The cursor holds while the lean is beyond the dead zone (and at least
# MIN_HOLD degrees), until it's back within this fraction of it
RELEASE = 0.5
MIN_HOLD = 0.5

# Holding, the cursor goes back to where it was when the lean was last at
# rest, if that's this recent (s)
ROLLBACK = 0.5

# Back at rest, the cursor stays this long (s) before following again
SETTLE = 0.3

# The head and eyes' position moving this far (cm) from where it was at rest
# ends a hold: the user is looking elsewhere
ESCAPE = 20.0

# A correction (the cursor's distance from the head and eyes' position) is
# at most this (cm)
MAX_CORRECTION = 6.0

# A correction fades with this time constant (s), and is dropped when the
# head and eyes move this far (cm) from where it was made
FADE = 30.0
RESET_DISTANCE = 10.0

# A joystick update holds this long (s) without a new one
STALE_AFTER = 0.5


class AssistFilter:
    """
    The cursor, from the head and eyes' positions and a joystick's lean
    (degrees) and velocity (x right, y down), in cm from the screen's
    top-left corner. Timestamps are in ms.
    """

    def __init__(self, speed=None, deadzone=None):
        self.speed = float(DEFAULT_SPEED if speed is None else speed)
        deadzone = DEFAULT_DEADZONE if deadzone is None else deadzone
        self.hold_angle = max(deadzone, MIN_HOLD)
        self.release_angle = RELEASE * self.hold_angle
        self.cursor = None
        self.correction = np.zeros(2)  # cursor - position, while following
        self.state = "following"  # or "holding", "settling"
        self._t = None  # time (s) the cursor is at
        self._z = None  # the latest position
        self._lean = 0.0  # the joystick's latest lean (degrees)
        self._velocity = np.zeros(2)
        self._pushed = None  # time (s) of the latest joystick update
        # When the lean was last at rest: (time, cursor, position)
        self._rest = None
        self._held_at = None  # position the hold measures escaping from
        self._escaped = False  # no holding until the lean is at rest
        self._settled = None  # time (s) settling ends
        self._anchor = None  # position the correction was made at

    def position(self, timestamp, xy):
        """A position from the head and eyes; returns the cursor."""
        t = timestamp / 1000
        z = self._z = np.asarray(xy, dtype=float)
        if self.cursor is None:
            self.cursor, self._t = z.copy(), t
            return self.cursor.copy()
        self._advance(t)

        if self.state == "holding":
            if not self._recent(t):
                self._release(t)  # no lean for a while (e.g. no face)
            elif _distance(z, self._held_at) > ESCAPE:
                self.state = "following"
                self._escaped = True
                self._drop_correction()
        if self.state == "settling" and t >= self._settled:
            self.state = "following"
            self.correction = self.cursor - z
            self._anchor = z
            self._limit_correction()

        if self.state == "following":
            # A correction belongs where it was made: drop it once the head
            # and eyes read far from there (looking elsewhere)
            anchor = self._anchor
            if anchor is not None and _distance(z, anchor) > RESET_DISTANCE:
                self._drop_correction()
            self.cursor = z + self.correction
        return self.cursor.copy()

    def joystick(self, timestamp, lean, velocity):
        """
        Update with the joystick's lean and velocity; returns the cursor, or
        None before the first position.
        """
        if self.cursor is None:
            return None
        t = timestamp / 1000
        self._advance(t)
        self._lean = float(np.linalg.norm(lean))
        self._velocity = np.asarray(velocity, dtype=float)
        self._pushed = t

        at_rest = self._lean <= self.release_angle
        if at_rest:
            self._escaped = False
        if self.state == "following" and at_rest:
            self._rest = (t, self.cursor.copy(), self._z)
        elif self.state == "holding" and at_rest:
            self._release(t)
        elif (
            self.state != "holding"
            and self._lean > self.hold_angle
            and not self._escaped
        ):
            self._hold(t)
        return self.cursor.copy()

    def _hold(self, t):
        # From where the cursor was before the lean moved the head and eyes
        rest = self._rest
        if rest is not None and t - rest[0] <= ROLLBACK:
            if self.state == "following":
                self.cursor = rest[1].copy()
            self._held_at = rest[2]
        elif self.state == "following":
            self._held_at = self._z
        self.state = "holding"

    def _recent(self, t):
        """Whether the latest joystick update still holds at time t (s)."""
        return self._pushed is not None and t - self._pushed <= STALE_AFTER

    def _release(self, t):
        self.state = "settling"
        self._settled = t + SETTLE

    def _drop_correction(self):
        self.correction = np.zeros(2)
        self._anchor = None

    def _limit_correction(self):
        """
        Keep the correction within MAX_CORRECTION: beyond it, the cursor
        moves towards the head and eyes.
        """
        size = float(np.linalg.norm(self.correction))
        if size > MAX_CORRECTION:
            excess = self.correction * (1 - MAX_CORRECTION / size)
            self.correction -= excess
            self.cursor -= excess

    def _advance(self, t):
        """
        Move the cursor to time t (s): holding, the joystick moves it at its
        last velocity until that's stale. The correction fades.
        """
        dt = t - self._t
        if dt <= 0:  # repeated or out of order
            return
        if self.state == "holding":
            moving = min(t, self._pushed + STALE_AFTER) - self._t
            if moving > 0:
                self.cursor += self.speed * self._velocity * moving
        self.correction *= math.exp(-dt / FADE)
        self._t = t


def _distance(a, b):
    return float(np.linalg.norm(a - b))
