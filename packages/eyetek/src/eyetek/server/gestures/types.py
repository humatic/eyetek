from enum import Enum


__all__ = [
    "Gesture",
    "GestureState",
    ]


class Gesture(Enum):

    SHOULDER_UP_LEFT = 1
    SHOULDER_UP_RIGHT = 2
    SHOULDER_UP_BOTH = 3
    HEAD_TILT_LEFT = 4
    HEAD_TILT_RIGHT = 5
    HEAD_TILT_EITHER = 6
    BROWS_UP = 7
    BROWS_DOWN = 8
    BLINK_LEFT = 9
    BLINK_RIGHT = 10
    BLINK_EITHER = 11
    BLINK_BOTH = 12
    PUCKER = 13
    SMILE = 14
    SMIRK_LEFT = 15
    SMIRK_RIGHT = 16


class GestureState(Enum):

    INACTIVE = 0
    ACTIVE = 1
