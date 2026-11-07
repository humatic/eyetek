"""
Eyetek Mouse: the desktop app that moves the system's pointer where the
user points and clicks with gestures. It's a separate package
(eyetek-mouse), built on the API like any app. Eyetek keeps its settings in
each profile (settings.py's MouseSettings), the web app edits them, and
/meta lists the actions a gesture can trigger, from here.
"""

from enum import StrEnum
from typing import Literal, NamedTuple


class MouseAction(StrEnum):
    """What a gesture can trigger."""

    LEFT_CLICK = "left_click"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    MIDDLE_CLICK = "middle_click"
    SCROLL = "scroll"
    PAUSE = "pause"
    SETTINGS = "settings"


# How an action follows its gesture: a click fires when the gesture starts;
# a hold lasts as long as the gesture does (a button stays down, so a short
# gesture clicks and a long one drags); a special action controls the mouse
# itself
MouseActionKind = Literal["click", "hold", "special"]


class MouseActionInfo(NamedTuple):
    label: str
    description: str
    kind: MouseActionKind


MOUSE_ACTIONS = {
    MouseAction.LEFT_CLICK: MouseActionInfo(
        "Left click",
        "The left button is down while the gesture lasts: a short gesture "
        "clicks, a long one drags.",
        "hold",
    ),
    MouseAction.DOUBLE_CLICK: MouseActionInfo(
        "Double click",
        "Two left clicks where you point.",
        "click",
    ),
    MouseAction.RIGHT_CLICK: MouseActionInfo(
        "Right click",
        "The right button is down while the gesture lasts.",
        "hold",
    ),
    MouseAction.MIDDLE_CLICK: MouseActionInfo(
        "Middle click",
        "The middle button is down while the gesture lasts.",
        "hold",
    ),
    MouseAction.SCROLL: MouseActionInfo(
        "Scroll",
        "While the gesture lasts, looking above or below where it started "
        "scrolls up or down.",
        "hold",
    ),
    MouseAction.PAUSE: MouseActionInfo(
        "Pause",
        "Stops the mouse from moving and clicking until the gesture is made "
        "again. Held, it opens the mouse's menu.",
        "special",
    ),
    MouseAction.SETTINGS: MouseActionInfo(
        "Settings",
        "Opens the mouse's settings in the web app. The menu offers them too.",
        "special",
    ),
}
assert set(MOUSE_ACTIONS) == set(MouseAction)
