"""
Body assist: leaning offsets the cursor from where the head and eyes put it.

The head and eyes say roughly where the user looks, give or take an error
of a few cm; leaning moves the cursor onto the exact spot. The cursor is
where the head and eyes put it, plus an offset that the lean sets, like a
joystick that sets a position rather than a speed: none within the dead
zone, then growing with the lean, REACH cm per unit of the joystick's
velocity (so 1 cm per degree past the dead zone at the default
sensitivity), until FULL_LEAN degrees past it. So the largest offset
follows from the sensitivity:

    max offset = REACH * sensitivity * FULL_LEAN  (6 cm by default)

Sitting back up, the offset goes: at rest, the head and eyes move the
cursor just as without Body assist. Leaning moves the head too, and with it
where the head and eyes put the cursor; the user sees the sum, and leans
until the cursor is on the spot.
"""

import numpy as np

from .body import DEFAULT_SENSITIVITY


# The offset (cm) per unit of the joystick's velocity
REACH = 10.0

# Degrees of lean past the dead zone where the offset stops growing
FULL_LEAN = 6.0

# A joystick update holds this long (s) without a new one
STALE_AFTER = 0.5


def max_offset(sensitivity=None):
    """The largest offset (cm), for the joystick's sensitivity."""
    if sensitivity is None:
        sensitivity = DEFAULT_SENSITIVITY
    return REACH * sensitivity * FULL_LEAN


class AssistFilter:
    """
    The cursor, from the head and eyes' positions and a joystick's velocity
    (x right, y down), in cm from the screen's top-left corner. Timestamps
    are in ms.
    """

    def __init__(self, sensitivity=None):
        self.max_offset = max_offset(sensitivity)
        self.offset = np.zeros(2)
        self._pushed = None  # time (s) of the latest joystick update

    def position(self, timestamp, xy):
        """A position from the head and eyes; returns the cursor."""
        cursor = np.asarray(xy, dtype=float)
        t = timestamp / 1000
        if self._pushed is not None and t - self._pushed <= STALE_AFTER:
            cursor = cursor + self.offset
        return cursor

    def joystick(self, timestamp, velocity):
        """Update with the joystick's velocity; sets the offset."""
        offset = REACH * np.asarray(velocity, dtype=float)
        size = float(np.linalg.norm(offset))
        if size > self.max_offset:
            offset *= self.max_offset / size
        self.offset = offset
        self._pushed = timestamp / 1000
