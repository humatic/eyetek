import os

import pytest

from eyetek.assets import get_base_model_path
from eyetek.camera import CameraInfo
from eyetek.config import PipelineConfig
from eyetek.gestures.train import new_camera_model
from eyetek.pipeline import PipelineError, resolve_pipeline
from eyetek.registry import ModelRegistry
from eyetek.settings import Settings


def camera(index, uid):
    return CameraInfo(
        index, f"Cam {index}", 200, "V4L2", f"/dev/video{index}", 1, index,
        "test", uid,
    )  # fmt: skip


CAM0 = camera(0, "0000000000000000")
CAM2 = camera(2, "2222222222222222")
CAMERAS = [CAM0, CAM2]


@pytest.fixture
def registry(tmp_path):
    registry = ModelRegistry(
        calib_dir=str(tmp_path / "calib"),
        gesture_dir=str(tmp_path / "gesture"),
    )
    calib = registry.model_dir("tracking")
    for name, cam in (("model_1_0100.pt", CAM0), ("model_2_0100.pt", CAM2)):
        path = os.path.join(calib, name)
        open(path, "wb").close()
        registry.register("tracking", path, camera_uid=cam.camera_uid)
    gesture_path = os.path.join(registry.model_dir("gesture"), "g.pt")
    new_camera_model(CAM2.camera_uid).save(
        gesture_path, cam_uid=CAM2.camera_uid, time_ms=1
    )
    return registry


def resolve(registry, settings=None, **config):
    config = PipelineConfig.model_validate(config)
    return resolve_pipeline(config, registry, settings, cameras=CAMERAS)


def test_defaults(registry):
    p = resolve(registry)
    assert p.tracking_cameras == [CAM0]  # first camera
    assert p.cameras == [CAM0]
    assert p.models == {CAM0.camera_uid: "model_1_0100.pt"}
    assert p.weights == [1, 1, 3]
    assert not p.gestures_enabled


def test_camera_selection(registry):
    assert resolve(
        registry, tracking=dict(cameras=["2"])
    ).tracking_cameras == [CAM2]
    assert resolve(
        registry, tracking=dict(cameras=["Cam 2"])
    ).tracking_cameras == [CAM2]
    settings = Settings.model_validate(dict(tracking=dict(cameras=["Cam 2"])))
    assert resolve(registry, settings).tracking_cameras == [CAM2]
    with pytest.raises(PipelineError, match="Camera not connected: Cam 9"):
        resolve(registry, tracking=dict(cameras=["Cam 9"]))


def test_several_tracking_cameras(registry):
    # Each with its own calibration; a missing one is skipped
    p = resolve(registry, tracking=dict(cameras=["2", "Cam 9", "Cam 0"]))
    assert p.tracking_cameras == [CAM2, CAM0]
    assert p.models == {
        CAM2.camera_uid: "model_2_0100.pt",
        CAM0.camera_uid: "model_1_0100.pt",
    }
    kwargs = p.instance_kwargs()
    assert kwargs["cameras"] == [CAM2, CAM0]
    inference = kwargs["inference_kwargs"]
    assert inference["cameras"] == [CAM2.camera_uid, CAM0.camera_uid]
    assert set(inference["model_paths"]) == set(inference["cameras"])
    # One model for all, when asked
    p = resolve(
        registry, tracking=dict(cameras=["0", "2"], model="model_2_0100.pt")
    )
    assert set(p.models.values()) == {"model_2_0100.pt"}


def test_no_cameras(registry):
    with pytest.raises(PipelineError):
        resolve_pipeline(PipelineConfig(), registry, cameras=[])


def test_tracking_model_selection(registry):
    uid = CAM0.camera_uid
    p = resolve(registry, tracking=dict(model="base"))
    assert p.models == {uid: "base"}
    assert p.model_paths == {uid: get_base_model_path()}
    p = resolve(registry, tracking=dict(enabled=False))
    assert p.models == {uid: "base"}
    with pytest.raises(PipelineError):
        resolve(registry, tracking=dict(model="model_9_0100.pt"))


def test_tracking_falls_back_to_base_model(tmp_path):
    empty = ModelRegistry(str(tmp_path / "c"), str(tmp_path / "g"))
    assert resolve(empty).models == {CAM0.camera_uid: "base"}


def test_weights(registry):
    assert resolve(registry, tracking=dict(mode="eyes")).weights == [1, 1, 0]
    p = resolve(registry, tracking=dict(mode="eyes", weights=(1, 2, 3)))
    assert p.weights == [1, 2, 3]


def test_body_mode_runs_the_joystick_alone(registry):
    p = resolve(registry)
    assert p.joystick is None
    kwargs = p.instance_kwargs()["inference_kwargs"]
    assert kwargs["positions"] and kwargs["lean_landmarks"] is None

    joystick = dict(sensitivity=0.2, invert_y=True, landmarks="shoulders")
    p = resolve(registry, tracking=dict(mode="body", joystick=joystick))
    assert p.weights is None
    kwargs = p.instance_kwargs()["inference_kwargs"]
    assert not kwargs["positions"]  # the joystick alone
    assert kwargs["lean_landmarks"] == "shoulders"
    assert kwargs["filter_kwargs"]["joystick_kwargs"] == dict(
        sensitivity=0.2, deadzone=None, invert_y=True
    )


def test_body_assist_offsets_the_positions(registry):
    joystick = dict(assist=True, sensitivity=0.2)
    p = resolve(registry, tracking=dict(mode="head", joystick=joystick))
    assert p.weights == [0, 0, 1] and p.assist
    kwargs = p.instance_kwargs()["inference_kwargs"]
    assert kwargs["positions"] and kwargs["lean_landmarks"] == "face"
    filter_kwargs = kwargs["filter_kwargs"]
    assert filter_kwargs["joystick_kwargs"] == dict(
        sensitivity=0.2, deadzone=None, invert_y=False
    )
    assert filter_kwargs["assist_kwargs"] == dict(sensitivity=0.2)

    # Not in the Body mode, which has no positions, nor with custom weights
    p = resolve(registry, tracking=dict(mode="body", joystick=joystick))
    assert p.joystick is not None and not p.assist
    kwargs = p.instance_kwargs()["inference_kwargs"]
    assert "assist_kwargs" not in kwargs["filter_kwargs"]
    p = resolve(registry, tracking=dict(weights=(1, 1, 0), joystick=joystick))
    assert p.joystick is None and not p.assist

    with pytest.raises(PipelineError, match="Body assist needs face"):
        resolve(registry, tracking=dict(joystick=joystick), face=False)


def test_the_joystick_needs_its_landmarks(registry):
    # The head's pose comes from face landmarking, and the other landmark
    # sets from pose landmarking
    resolve(registry, tracking=dict(mode="body"), pose=False)
    with pytest.raises(PipelineError, match="needs face landmarking"):
        resolve(registry, tracking=dict(mode="body"), face=False)
    tracking = dict(mode="body", joystick=dict(landmarks="head"))
    resolve(registry, tracking=tracking, face=False)
    with pytest.raises(PipelineError, match="needs pose landmarking"):
        resolve(registry, tracking=tracking, pose=False)


def test_weights_override_the_body_mode(registry):
    # As calibration does: positions are mixed, without the joystick
    p = resolve(registry, tracking=dict(mode="body", weights=(1, 1, 0)))
    assert p.weights == [1, 1, 0] and p.joystick is None
    kwargs = p.instance_kwargs()["inference_kwargs"]
    assert kwargs["positions"] and kwargs["lean_landmarks"] is None
    assert "joystick_kwargs" not in kwargs["filter_kwargs"]


def test_gestures_on_another_camera(registry):
    p = resolve(registry, gestures=dict(enabled=True, cameras=["2"]))
    assert p.gesture_cameras == [CAM2]
    assert p.cameras == [CAM0, CAM2]
    assert p.tracking_cameras == [CAM0]  # the gesture camera doesn't track
    assert p.gesture_model_ids == ["g.pt"]
    kwargs = p.instance_kwargs()
    assert kwargs["inference_kwargs"]["cameras"] == [CAM0.camera_uid]
    gesture_kwargs = kwargs["inference_kwargs"]["gesture_kwargs"]
    assert gesture_kwargs["model_paths"] == p.gesture_model_paths
    # Gesture cameras default to the tracking cameras
    settings = Settings.model_validate(dict(tracking=dict(cameras=["2"])))
    p = resolve(registry, settings, gestures=dict(enabled=True))
    assert p.gesture_cameras == [CAM2] and p.cameras == [CAM2]
    # A gesture camera that isn't connected disables gestures
    p = resolve(registry, gestures=dict(enabled=True, cameras=["Cam 9"]))
    assert not p.gestures_enabled and p.gesture_cameras == []


def test_reported_gestures(registry):
    every = resolve(registry, gestures=dict(enabled=True, cameras=["2"]))
    assert every.gestures_enabled and every.gestures == []  # all of them
    some = resolve(
        registry,
        gestures=dict(enabled=True, cameras=["2"], gestures=["SMILE"]),
    )
    assert some.gestures_enabled and some.gestures == ["SMILE"]
    # Reporting none runs no gesture model at all
    none = resolve(
        registry, gestures=dict(enabled=True, cameras=["2"], gestures=[])
    )
    assert not none.gestures_enabled and none.gesture_cameras == []
    assert none.cameras == [CAM0]


def test_extra_cameras_stream_but_dont_track(registry):
    p = resolve(registry, extra_cameras=["2", "Missing camera", "0"])
    assert p.extra_cameras == [CAM2, CAM0]  # the missing one is skipped
    assert p.cameras == [CAM0, CAM2]
    assert p.tracking_cameras == [CAM0]  # CAM0 tracks, so it stays
    kwargs = p.instance_kwargs()
    assert kwargs["cameras"] == [CAM0, CAM2]
    assert kwargs["inference_kwargs"]["cameras"] == [CAM0.camera_uid]


def test_gestures_without_a_model_are_disabled(registry):
    p = resolve(registry, gestures=dict(enabled=True))  # CAM0 has none
    assert not p.gestures_enabled
    assert p.gesture_cameras == []
    kwargs = p.instance_kwargs()
    assert kwargs["inference_kwargs"]["gesture_kwargs"] is False


def test_camera_specs_reach_the_model(registry):
    fov = dict(resolution=[640, 480], degrees=[54.4, 41.9], source="manual")
    settings = Settings.model_validate(
        dict(cameras={CAM0.camera_uid: dict(fov=fov, built_in=True)})
    )
    p = resolve(registry, settings)
    assert p.camera_specs == {
        CAM0.camera_uid: dict(fov={"640x480": [54.4, 41.9]}, fixed=True)
    }
    kwargs = p.instance_kwargs()["inference_kwargs"]
    assert kwargs["camera_specs"] == p.camera_specs
    # Unknown cameras have no spec; without settings, none do
    p = resolve(registry, settings, tracking=dict(cameras=[CAM2.name]))
    assert p.camera_specs == {}
    assert resolve(registry).camera_specs == {}


def test_several_cameras_are_weighted_by_their_error_maps(registry):
    rms = {part: [1.0] * 4 for part in ("eye_l", "eye_r", "head")}
    corners = [[0, 0], [1, 0], [0, 1], [1, 1]]
    error_map = dict(version=1, corners=corners, rms=rms)
    for name in ("model_1_0100.pt", "model_2_0100.pt"):
        path = registry.path("tracking", name)
        registry.register("tracking", path, error_map=error_map)
    both = resolve(registry, tracking=dict(cameras=["0", "2"]))
    assert both.error_maps == {
        CAM0.camera_uid: error_map,
        CAM2.camera_uid: error_map,
    }
    filter_kwargs = both.instance_kwargs()["inference_kwargs"]["filter_kwargs"]
    assert filter_kwargs["error_maps"] == both.error_maps
    # One camera: nothing to weigh
    one = resolve(registry, tracking=dict(cameras=["0"]))
    assert one.error_maps == {}
    filter_kwargs = one.instance_kwargs()["inference_kwargs"]["filter_kwargs"]
    assert "error_maps" not in filter_kwargs


def test_instance_kwargs(registry):
    p = resolve(
        registry,
        tracking=dict(mode="head", smoothing=0),
        face=True,
        pose=False,
        broadcast_video=True,
    )
    kwargs = p.instance_kwargs()
    assert kwargs["cameras"] == [CAM0]
    assert kwargs["landmark_kwargs"] == dict(face=True, pose=False)
    assert kwargs["broadcast_video"] is True
    mixer = kwargs["inference_kwargs"]["filter_kwargs"]["mixer_kwargs"]
    assert mixer == dict(weights=[0, 0, 1], adaptive_thresh=False)
    # Default smoothing leaves the filter's own default in place
    mixer = resolve(registry).instance_kwargs()["inference_kwargs"][
        "filter_kwargs"
    ]["mixer_kwargs"]
    assert mixer["adaptive_thresh"] is None
