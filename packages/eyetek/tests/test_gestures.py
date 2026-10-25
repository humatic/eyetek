import pytest

from eyetek.gestures import (
    COMBINED_GESTURES,
    GESTURE_GROUPS,
    RECORDABLE_GESTURES,
    Gesture,
    GestureState,
    RawGestureAggregator,
    as_gesture,
    get_combined_gestures,
    get_gesture_group,
)
from eyetek.gestures.model import load_gesture_model, load_gesture_models
from eyetek.gestures.processor import GestureAccumulator
from eyetek.gestures.train import new_camera_model
from eyetek.messages import RawGesture


CAM = "0123456789abcdef"


# --- Gesture registry ------------------------------------------------------


def test_every_gesture_is_recordable_or_combined():
    assert set(RECORDABLE_GESTURES) | set(COMBINED_GESTURES) == set(Gesture)
    assert not set(RECORDABLE_GESTURES) & set(COMBINED_GESTURES)


def test_enum_values_are_stable():
    # Values go over the wire in RawGesture/DiscreteGesture messages
    assert Gesture.SHOULDER_UP_LEFT.value == 1
    assert Gesture.BLINK_BOTH.value == 16
    assert Gesture.SMIRK_RIGHT.value == 20
    assert GestureState.ACTIVE.value == 1


def test_as_gesture():
    assert as_gesture("SMILE") is Gesture.SMILE
    assert as_gesture(18) is Gesture.SMILE
    assert as_gesture(Gesture.SMILE) is Gesture.SMILE
    with pytest.raises(TypeError):
        as_gesture(1.5)


def test_gesture_groups():
    assert get_gesture_group(Gesture.BLINK_LEFT).name == "eyes_brows"
    assert get_gesture_group("mouth").source == "face"
    assert get_gesture_group("shoulders").source == "pose"
    # Combined gestures resolve to their components' group
    assert get_gesture_group(Gesture.HEAD_TILT_EITHER).name == "head"
    assert Gesture.BLINK_EITHER in get_combined_gestures("eyes_brows")
    with pytest.raises(KeyError):
        get_gesture_group("nope")
    assert len({g.name for g in GESTURE_GROUPS}) == len(GESTURE_GROUPS)


# --- Discretizing raw signals ----------------------------------------------


def test_accumulator_activates_on_sustained_signal():
    acc = GestureAccumulator()
    values = [acc(i / 30, 1.0) for i in range(30)]
    assert values[0] == 0.0
    assert values[-1] == 1.0
    acc = GestureAccumulator()
    assert max(acc(i / 30, 0.0) for i in range(30)) == 0.0


def _raw(t_ms, signal, gesture=Gesture.SMILE):
    return RawGesture(CAM, t_ms, gesture.value, signal, 0.0)


def test_aggregator_emits_state_changes_only():
    agg = RawGestureAggregator()
    events = []
    t = 10_000
    for signal, duration_ms in ((1.0, 500), (0.0, 1000)):
        for _ in range(duration_ms // 33):
            t += 33
            msg = agg(_raw(t, signal))
            if msg:
                events.append(msg)
    states = [GestureState(e.state) for e in events]
    assert states == [GestureState.ACTIVE, GestureState.INACTIVE]
    assert all(e.type == Gesture.SMILE.value for e in events)
    # The release is held back by the shadow period (0.4 s)
    assert events[1].timestamp - events[0].timestamp > 400


# --- Gesture model files ---------------------------------------------------


def test_untrained_model_save_and_load(tmp_path):
    model = new_camera_model(CAM)
    path = tmp_path / "gestures.pt"
    model.save(path, cam_uid=CAM, time_ms=1)
    loaded, data = load_gesture_model(path, device="cpu")
    assert data["cam_uid"] == CAM
    assert loaded.trained_groups() == []
    assert set(data["groups"]) == {g.name for g in GESTURE_GROUPS}


def test_load_models_keeps_newest_per_camera(tmp_path):
    paths = []
    for time_ms in (1, 3, 2):
        path = tmp_path / f"g{time_ms}.pt"
        new_camera_model(CAM).save(path, cam_uid=CAM, time_ms=time_ms)
        paths.append(path)
    models = load_gesture_models(paths, device="cpu")
    assert list(models) == [CAM]
    assert models[CAM][1]["time_ms"] == 3


def test_outdated_model_is_rejected(tmp_path):
    import torch

    path = tmp_path / "old.pt"
    model = new_camera_model(CAM)
    model.save(path, cam_uid=CAM, time_ms=1)
    data = torch.load(path, weights_only=True)
    data["format_version"] = 1
    torch.save(data, path)
    with pytest.raises(ValueError):
        load_gesture_model(path, device="cpu")


def test_calibration_directions_cover_recordable_gestures():
    from eyetek.gestures import CALIBRATION_DIRECTIONS

    assert set(CALIBRATION_DIRECTIONS) == set(RECORDABLE_GESTURES)
    assert set(CALIBRATION_DIRECTIONS.values()) <= {
        "up",
        "down",
        "left",
        "right",
    }
