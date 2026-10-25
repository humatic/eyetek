"""
Tracking modes: what moves the cursor.

The inference pipeline produces three screen position estimates (left eye,
right eye, head) and mixes them with these weights into the final position.
"""

from typing import Literal, NamedTuple


class TrackMode(NamedTuple):
    label: str
    weights: tuple[float, float, float]  # left eye, right eye, head


TRACK_MODES = {
    "head_eyes": TrackMode("Head + Eyes", (1, 1, 3)),
    "head": TrackMode("Head", (0, 0, 1)),
    "eyes": TrackMode("Eyes", (1, 1, 0)),
}

DEFAULT_TRACK_MODE = "head_eyes"

TrackModeId = Literal["head_eyes", "head", "eyes"]
assert set(TrackModeId.__args__) == set(TRACK_MODES)


def mixer_weights(mode=None):
    """Mixer weights for a tracking mode id (default: Head + Eyes)."""
    mode = mode or DEFAULT_TRACK_MODE
    try:
        return list(TRACK_MODES[mode].weights)
    except KeyError:
        raise ValueError(f"Unknown tracking mode: {mode!r}")
