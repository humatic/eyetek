"""Moving data stored under cameras' former UIDs to their present ones."""

import json
import os

import torch

from eyetek.camera import CameraInfo, create_camera_uid
from eyetek.gestures.data import find_gesture_recordings
from eyetek.gestures.train import new_camera_model
from eyetek.model import Model, load_model
from eyetek.registry import ModelRegistry
from eyetek.settings import SettingsStore
from eyetek.uid_migration import find_renames, migrate_camera_uids

INSTANCE = "inst1"


def camera(name, path, uid, vid=0xC40, pid=0x591):
    return CameraInfo(0, name, 200, "V4L2", path, vid, pid, "test", uid)


def old_uid(name, path, vid=0xC40, pid=0x591):
    return create_camera_uid(
        name=name, backend_name="V4L2", vid=vid, pid=pid, path=path,
        instance_uid=INSTANCE,
    )  # fmt: skip


def test_find_renames():
    c615 = camera("C615", "/dev/video0", "a" * 16, vid=0x46D, pid=0x82C)
    renames = find_renames([c615], INSTANCE)
    # Any device number it had, as the only camera of its kind
    assert renames[old_uid("C615", "/dev/video0", 0x46D, 0x82C)] == "a" * 16
    assert renames[old_uid("C615", "/dev/video6", 0x46D, 0x82C)] == "a" * 16

    # Identical cameras: each only claims its present number's
    one = camera("Arducam", "/dev/video2", "b" * 16)
    two = camera("Arducam", "/dev/video4", "c" * 16)
    renames = find_renames([one, two], INSTANCE)
    assert renames == {
        old_uid("Arducam", "/dev/video2"): "b" * 16,
        old_uid("Arducam", "/dev/video4"): "c" * 16,
    }


def write_recording(folder, uid, extra=None):
    folder.mkdir(parents=True)
    meta = dict(
        uid="r", cameras=[dict(camera_uid=uid, name="Cam")],
        extra=extra or {}, system=dict(cameras={uid: dict(fov=None)}),
    )  # fmt: skip
    (folder / "record.json").write_text(json.dumps(meta))
    (folder / f"camera_{uid[:6]}.npz").write_bytes(b"npz")
    (folder / f"camera_{uid[:6]}.mp4").write_bytes(b"mp4")
    return folder


def test_migration(tmp_path):
    old, new, other = "0123456789abcdef", "fedcba9876543210", "1" * 16
    renames = {old: new}

    store = SettingsStore(str(tmp_path / "settings.json"))
    store.update(
        dict(
            tracking=dict(cameras=[old, "Side cam"]),
            gestures=dict(cameras=[old]),
            extra_cameras=[old],
            cameras={old: dict(built_in=True), other: dict(built_in=False)},
        )
    )
    store.create_profile("Alex")
    store.set_active_calibration(old, "model_1_0100.pt", "alex")

    registry = ModelRegistry(
        str(tmp_path / "calib"), str(tmp_path / "gesture")
    )
    # A calibration whose run is the camera's
    calib = os.path.join(registry.model_dir("tracking"), "model_1_0100.pt")
    model = Model(max_runs=4, max_cams=4)
    run_id, _ = model.system._register_uids(
        bytes(range(16)), bytes.fromhex(old.zfill(64))
    )
    model.save(calib)
    registry.register("tracking", calib, camera_uid=old)
    # A gesture model, and recordings
    gesture = os.path.join(registry.model_dir("gesture"), "g.pt")
    new_camera_model(old).save(gesture, cam_uid=old, time_ms=1)
    rec_calib = write_recording(tmp_path / "calib" / "record_1", old)
    rec_gesture = write_recording(
        tmp_path / "gesture" / "record_2", old,
        extra=dict(
            settings=dict(gesture_type="SMILE"), camera=dict(camera_uid=old)
        ),
    )  # fmt: skip
    rec_other = write_recording(tmp_path / "record" / "record_3", other)

    dirs = [tmp_path / "calib", tmp_path / "gesture", tmp_path / "record"]
    assert migrate_camera_uids(renames, store, registry, dirs) > 0

    # The settings, in every profile
    settings = store.get()
    assert settings.tracking.cameras == [new, "Side cam"]
    assert settings.gestures.cameras == [new]
    assert settings.extra_cameras == [new]
    assert set(settings.cameras) == {new, other}
    assert settings.cameras[new].built_in is True
    alex = store.settings_of("alex")
    assert alex.tracking.calibrations == {new: "model_1_0100.pt"}
    # The calibration: its metadata, and its camera's run
    assert registry.get("tracking", "model_1_0100.pt").camera_uid == new
    system = load_model(calib, device="cpu").system
    assert system.run_id_for_camera(new) == run_id
    assert system.run_id_for_camera(old) is None
    # The gesture model
    assert registry.get("gesture", "g.pt").camera_uid == new
    assert torch.load(gesture, weights_only=True)["cam_uid"] == new
    # The recordings: their metadata, and per-camera files
    for folder in (rec_calib, rec_gesture):
        meta = json.loads((folder / "record.json").read_text())
        assert meta["cameras"][0]["camera_uid"] == new
        assert list(meta["system"]["cameras"]) == [new]
        assert sorted(os.listdir(folder)) == [
            f"camera_{new[:6]}.mp4", f"camera_{new[:6]}.npz", "record.json"
        ]  # fmt: skip
    meta = json.loads((rec_gesture / "record.json").read_text())
    assert meta["extra"]["camera"]["camera_uid"] == new
    assert find_gesture_recordings(new, str(tmp_path / "gesture")) != {}
    # Other cameras' are left alone
    assert f"camera_{other[:6]}.npz" in os.listdir(rec_other)

    # Once moved, there's nothing left to move
    assert migrate_camera_uids(renames, store, registry, dirs) == 0


def test_engine_moves_data_when_it_sees_the_camera(make_engine, tmp_path):
    from eyetek.common import get_platform_info

    instance = get_platform_info()["instance_uid"]
    old = create_camera_uid(
        name="Cam", backend_name="V4L2", vid=1, pid=2, path="/dev/video2",
        instance_uid=instance,
    )  # fmt: skip
    new = "fedcba9876543210"
    cam = CameraInfo(2, "Cam", 200, "V4L2", "/dev/video2", 1, 2, "test", new)
    # Settings from before the camera's UID changed (the engine's file)
    SettingsStore(str(tmp_path / "settings.json")).update(
        dict(tracking=dict(cameras=[old], calibrations={old: "m.pt"}))
    )
    engine = make_engine([cam])
    tracking = engine.settings.get().tracking
    assert tracking.cameras == [new]
    assert tracking.calibrations == {new: "m.pt"}
