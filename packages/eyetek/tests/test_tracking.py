import pytest

from eyetek.tracking import DEFAULT_TRACK_MODE, TRACK_MODES, mixer_weights


def test_track_modes():
    assert DEFAULT_TRACK_MODE in TRACK_MODES
    assert mixer_weights("head") == [0, 0, 1]
    assert mixer_weights("eyes") == [1, 1, 0]
    assert mixer_weights() == mixer_weights("head_eyes") == [1, 1, 3]
    with pytest.raises(ValueError):
        mixer_weights("feet")
