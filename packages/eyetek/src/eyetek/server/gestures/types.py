from enum import Enum


__all__ = [
    "Gesture",
    "GestureState",
    "as_gesture",
    ]


class Gesture(Enum):

    SHOULDER_UP_LEFT = 1
    SHOULDER_UP_RIGHT = 2
    SHOULDER_UP_BOTH = 3
    HEAD_TURN_LEFT = 4
    HEAD_TURN_RIGHT = 5
    HEAD_NOD_UP = 6
    HEAD_NOD_DOWN = 7
    HEAD_TILT_LEFT = 8
    HEAD_TILT_RIGHT = 9
    HEAD_TILT_EITHER = 10
    BROWS_UP = 11
    BROWS_DOWN = 12
    BLINK_LEFT = 13
    BLINK_RIGHT = 14
    BLINK_EITHER = 15
    BLINK_BOTH = 16
    PUCKER = 17
    SMILE = 18
    SMIRK_LEFT = 19
    SMIRK_RIGHT = 20


HEAD_TILT_EITHER_DEPENDS = [Gesture.HEAD_TILT_LEFT, Gesture.HEAD_TILT_RIGHT]
BLINK_EITHER_DEPENDS = [Gesture.BLINK_LEFT, Gesture.BLINK_RIGHT]


class GestureState(Enum):

    INACTIVE = 0
    ACTIVE = 1


def as_gesture(x):
    """Return the corresponding Gesture object given a name or value."""
    if isinstance(x, Gesture):
        return x
    if isinstance(x, int):
        return Gesture(x)
    if isinstance(x, str):
        return Gesture[x]
    raise TypeError("Unrecognized Gesture type: %s" % type(x))
