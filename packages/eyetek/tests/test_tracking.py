import pytest

from eyetek.tracking import (
    DEFAULT_TRACK_MODE,
    TRACK_MODES,
    mixer_weights,
    track_mode,
)


def test_track_modes():
    assert DEFAULT_TRACK_MODE in TRACK_MODES
    assert mixer_weights("head") == [0, 0, 1]
    assert mixer_weights("eyes") == [1, 1, 0]
    assert mixer_weights() == mixer_weights("head_eyes") == [1, 1, 3]
    with pytest.raises(ValueError):
        mixer_weights("feet")


def test_body_mode_uses_the_joystick_instead_of_mixing():
    assert mixer_weights("body") is None
    assert track_mode("body").joystick
    assert not any(track_mode(m).joystick for m in ("head_eyes", "head"))
