import os

import pytest

from eyetek.gestures.train import new_camera_model
from eyetek.registry import ModelNotFound, ModelRegistry
from eyetek.settings import Settings


CAM1 = "1111111111111111"
CAM2 = "2222222222222222"


@pytest.fixture
def registry(tmp_path):
    return ModelRegistry(
        calib_dir=str(tmp_path / "calib"),
        gesture_dir=str(tmp_path / "gesture"),
    )


def add_tracking(registry, name, **meta):
    path = os.path.join(registry.model_dir("tracking"), name)
    open(path, "wb").close()
    if meta:
        registry.register("tracking", path, **meta)
    return path


def add_gesture(registry, name, cam_uid, time_ms, recordings=None):
    path = os.path.join(registry.model_dir("gesture"), name)
    new_camera_model(cam_uid).save(
        path, cam_uid=cam_uid, time_ms=time_ms, recordings=recordings or {}
    )
    return path


def test_tracking_info_from_file_name(registry):
    add_tracking(registry, "model_1790000000_0167.pt")
    [info] = registry.list("tracking")
    assert info.id == "model_1790000000_0167.pt"
    assert info.created_ms == 1790000000000
    assert info.loss == pytest.approx(1.67)
    assert info.camera_uid is None


def test_register_and_label(registry):
    path = add_tracking(registry, "model_1_0100.pt")
    info = registry.register(
        "tracking", path, camera_uid=CAM1, settings={"dwell_time": 2}
    )
    assert info.camera_uid == CAM1
    assert info.meta == {"settings": {"dwell_time": 2}}
    assert registry.update("tracking", info.id, label="Desk").label == "Desk"
    assert registry.get("tracking", info.id).label == "Desk"
    assert registry.update("tracking", info.id, label=None).label is None


def test_register_outside_directory_is_rejected(registry, tmp_path):
    with pytest.raises(ValueError):
        registry.register("tracking", str(tmp_path / "model_1_0100.pt"))


def test_invalid_and_missing_ids(registry):
    for bad in ("../x.pt", "x.txt", ""):
        with pytest.raises(ModelNotFound):
            registry.path("tracking", bad)
    with pytest.raises(ModelNotFound):
        registry.get("tracking", "model_1_0100.pt")


def test_list_filters_by_camera(registry):
    add_tracking(registry, "model_1_0100.pt", camera_uid=CAM1)
    add_tracking(registry, "model_2_0100.pt", camera_uid=CAM2)
    assert [i.id for i in registry.list("tracking", camera_uid=CAM2)] == [
        "model_2_0100.pt"
    ]


def test_active_tracking_model(registry):
    assert registry.active("tracking", CAM1) is None
    add_tracking(registry, "model_1_0100.pt")  # legacy: camera unknown
    assert registry.active("tracking", CAM1).id == "model_1_0100.pt"
    add_tracking(registry, "model_2_0100.pt", camera_uid=CAM1)
    add_tracking(registry, "model_3_0100.pt", camera_uid=CAM2)
    add_tracking(registry, "model_4_0100.pt")
    # Newest made for the camera beats newer legacy ones
    assert registry.active("tracking", CAM1).id == "model_2_0100.pt"
    # The settings' choice wins
    settings = Settings.model_validate(
        dict(tracking=dict(calibrations={CAM1: "model_4_0100.pt"}))
    )
    assert registry.active("tracking", CAM1, settings).id == "model_4_0100.pt"


def test_gesture_models(registry):
    add_gesture(registry, "g1.pt", CAM1, 1, recordings={"SMILE": "/r1"})
    add_gesture(registry, "g2.pt", CAM1, 2, recordings={"SMILE": "/r2"})
    add_gesture(registry, "g3.pt", CAM2, 3)
    infos = registry.list("gesture", camera_uid=CAM1)
    assert [i.id for i in infos] == ["g1.pt", "g2.pt"]
    assert infos[0].gestures == ["SMILE"]
    assert infos[0].created_ms == 1
    assert registry.active("gesture", CAM1).id == "g2.pt"
    assert registry.active("gesture", "unknown") is None


def test_outdated_gesture_model_is_listed_but_unusable(registry):
    import torch

    path = add_gesture(registry, "old.pt", CAM1, 1)
    data = torch.load(path, weights_only=True)
    data["format_version"] = 1
    torch.save(data, path)
    os.utime(path, (1, 1))  # invalidate the metadata cache
    [info] = registry.list("gesture")
    assert not info.usable and "outdated" in info.problem
    assert registry.active("gesture", CAM1) is None


def test_delete_removes_sidecars(registry):
    path = add_tracking(registry, "model_1_0100.pt", camera_uid=CAM1)
    stem = os.path.splitext(path)[0]
    open(f"{stem}.kwargs.json", "w").close()
    registry.delete("tracking", "model_1_0100.pt")
    assert os.listdir(registry.model_dir("tracking")) == []
