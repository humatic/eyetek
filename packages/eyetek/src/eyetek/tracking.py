"""
Tracking modes: what moves the cursor.

The inference pipeline produces three screen position estimates (left eye,
right eye, head) and mixes them with a mode's weights into the final
position. The Body mode has no positions: it sends the body joystick's
velocity (body.py, from leaning), and clients move the cursor with it.
"""

from typing import Literal, NamedTuple


class TrackMode(NamedTuple):
    label: str
    # Left eye, right eye, head; None if the mode has no positions
    weights: tuple[float, float, float] | None
    joystick: bool = False  # uses the body joystick (joystick events)


TRACK_MODES = {
    "head_eyes": TrackMode("Head + Eyes", (1, 1, 3)),
    "head": TrackMode("Head", (0, 0, 1)),
    "eyes": TrackMode("Eyes", (1, 1, 0)),
    "body": TrackMode("Body", None, joystick=True),
}

DEFAULT_TRACK_MODE = "head_eyes"

TrackModeId = Literal["head_eyes", "head", "eyes", "body"]
assert set(TrackModeId.__args__) == set(TRACK_MODES)


def track_mode(mode=None):
    """The TrackMode of a tracking mode id (default: Head + Eyes)."""
    mode = mode or DEFAULT_TRACK_MODE
    try:
        return TRACK_MODES[mode]
    except KeyError:
        raise ValueError(f"Unknown tracking mode: {mode!r}")


def mixer_weights(mode=None):
    """
    Mixer weights for a tracking mode id (default: Head + Eyes), or None if
    the mode has no positions.
    """
    weights = track_mode(mode).weights
    return None if weights is None else list(weights)
