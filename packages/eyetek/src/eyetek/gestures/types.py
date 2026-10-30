from enum import Enum
from typing import NamedTuple


__all__ = [
    "Gesture",
    "GestureState",
    "GestureGroup",
    "GESTURE_GROUPS",
    "COMBINED_GESTURES",
    "RECORDABLE_GESTURES",
    "CALIBRATION_DIRECTIONS",
    "CALIBRATION_INSTRUCTIONS",
    "as_gesture",
    "get_gesture_group",
    "get_combined_gestures",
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


class GestureState(Enum):
    INACTIVE = 0
    ACTIVE = 1


class GestureGroup(NamedTuple):
    """Mutually exclusive gestures sharing one landmark stream.

    At most one gesture per group is active at a time; gestures in different
    groups are independent and may happen together. Every gesture listed here
    has calibration recordings of its own.
    """

    name: str
    source: str  # landmark stream: "face" or "pose"
    gestures: tuple


GESTURE_GROUPS = (
    GestureGroup(
        "eyes_brows",
        "face",
        (
            Gesture.BLINK_LEFT,
            Gesture.BLINK_RIGHT,
            Gesture.BLINK_BOTH,
            Gesture.BROWS_UP,
            Gesture.BROWS_DOWN,
        ),
    ),
    GestureGroup(
        "mouth",
        "face",
        (
            Gesture.PUCKER,
            Gesture.SMILE,
            Gesture.SMIRK_LEFT,
            Gesture.SMIRK_RIGHT,
        ),
    ),
    GestureGroup(
        "head",
        "face",
        (
            Gesture.HEAD_TILT_LEFT,
            Gesture.HEAD_TILT_RIGHT,
            Gesture.HEAD_TURN_LEFT,
            Gesture.HEAD_TURN_RIGHT,
            Gesture.HEAD_NOD_UP,
            Gesture.HEAD_NOD_DOWN,
        ),
    ),
    GestureGroup(
        "shoulders",
        "pose",
        (
            Gesture.SHOULDER_UP_LEFT,
            Gesture.SHOULDER_UP_RIGHT,
            Gesture.SHOULDER_UP_BOTH,
        ),
    ),
)

# Combined gestures have no recordings of their own. Their components belong
# to one group, so the model reports them as the sum of the components'
# (mutually exclusive) probabilities.
COMBINED_GESTURES = {
    Gesture.HEAD_TILT_EITHER: (
        Gesture.HEAD_TILT_LEFT,
        Gesture.HEAD_TILT_RIGHT,
    ),
    Gesture.BLINK_EITHER: (Gesture.BLINK_LEFT, Gesture.BLINK_RIGHT),
}

RECORDABLE_GESTURES = tuple(
    g for group in GESTURE_GROUPS for g in group.gestures
)

_GROUP_BY_GESTURE = {
    g: group for group in GESTURE_GROUPS for g in group.gestures
}

# During a gesture calibration recording, the on-screen target sweeps out and
# back in this direction, and the user performs the gesture in time with it.
# Training reads the direction back from the recording's settings ("mode").
CALIBRATION_DIRECTIONS = {
    Gesture.SHOULDER_UP_LEFT: "up",
    Gesture.SHOULDER_UP_RIGHT: "up",
    Gesture.SHOULDER_UP_BOTH: "up",
    Gesture.HEAD_TURN_LEFT: "left",
    Gesture.HEAD_TURN_RIGHT: "right",
    Gesture.HEAD_NOD_UP: "up",
    Gesture.HEAD_NOD_DOWN: "down",
    Gesture.HEAD_TILT_LEFT: "left",
    Gesture.HEAD_TILT_RIGHT: "right",
    Gesture.BROWS_UP: "up",
    Gesture.BROWS_DOWN: "down",
    Gesture.BLINK_LEFT: "down",
    Gesture.BLINK_RIGHT: "down",
    Gesture.BLINK_BOTH: "down",
    Gesture.PUCKER: "up",
    Gesture.SMILE: "up",
    Gesture.SMIRK_LEFT: "left",
    Gesture.SMIRK_RIGHT: "right",
}

# What the user does as the target sweeps out (and undoes as it returns)
CALIBRATION_INSTRUCTIONS = {
    Gesture.SHOULDER_UP_LEFT: "Raise your left shoulder",
    Gesture.SHOULDER_UP_RIGHT: "Raise your right shoulder",
    Gesture.SHOULDER_UP_BOTH: "Raise both shoulders",
    Gesture.HEAD_TURN_LEFT: "Turn your head left",
    Gesture.HEAD_TURN_RIGHT: "Turn your head right",
    Gesture.HEAD_NOD_UP: "Tip your head up",
    Gesture.HEAD_NOD_DOWN: "Nod your head down",
    Gesture.HEAD_TILT_LEFT: "Tilt your head left",
    Gesture.HEAD_TILT_RIGHT: "Tilt your head right",
    Gesture.BROWS_UP: "Raise your eyebrows",
    Gesture.BROWS_DOWN: "Lower your eyebrows",
    Gesture.BLINK_LEFT: "Close your left eye",
    Gesture.BLINK_RIGHT: "Close your right eye",
    Gesture.BLINK_BOTH: "Close both eyes",
    Gesture.PUCKER: "Pucker your lips",
    Gesture.SMILE: "Smile broadly",
    Gesture.SMIRK_LEFT: "Smirk to the left",
    Gesture.SMIRK_RIGHT: "Smirk to the right",
}

# Every gesture is either recordable (in exactly one group) or combined
assert len(_GROUP_BY_GESTURE) == len(RECORDABLE_GESTURES)
assert set(RECORDABLE_GESTURES) | set(COMBINED_GESTURES) == set(Gesture)
assert all(
    len({_GROUP_BY_GESTURE[c] for c in components}) == 1
    for components in COMBINED_GESTURES.values()
)
assert set(CALIBRATION_DIRECTIONS) == set(RECORDABLE_GESTURES)
assert set(CALIBRATION_INSTRUCTIONS) == set(RECORDABLE_GESTURES)


def as_gesture(x):
    """Return the corresponding Gesture object given a name or value."""
    if isinstance(x, Gesture):
        return x
    if isinstance(x, int):
        return Gesture(x)
    if isinstance(x, str):
        return Gesture[x]
    raise TypeError("Unrecognized Gesture type: %s" % type(x))


def get_gesture_group(x):
    """Return the GestureGroup of a gesture, or a group by name.

    A combined gesture resolves to the group of its components.
    """
    if isinstance(x, GestureGroup):
        return x
    if isinstance(x, str) and x not in Gesture.__members__:
        for group in GESTURE_GROUPS:
            if group.name == x:
                return group
        raise KeyError(f"Unknown gesture group: {x}")
    gesture = as_gesture(x)
    gesture = COMBINED_GESTURES.get(gesture, (gesture,))[0]
    return _GROUP_BY_GESTURE[gesture]


def get_combined_gestures(group):
    """Combined gestures whose components belong to the given group."""
    group = get_gesture_group(group)
    return [
        g
        for g, components in COMBINED_GESTURES.items()
        if components[0] in group.gestures
    ]
