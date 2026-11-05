"""
Resolve a PipelineConfig into what the workers need: concrete cameras,
model file paths, and the keyword arguments of ServerInstance.
"""

import logging

from dataclasses import dataclass, field

from .assets import get_base_model_path
from .camera import CameraInfo, find_camera, list_opencv_cameras
from .registry import BASE_MODEL_ID
from .camera_specs import camera_specs_from_system
from .settings import system_info
from .tracking import track_mode


logger = logging.getLogger(__name__)


class PipelineError(ValueError):
    """The config can't be run (e.g. its camera isn't connected)."""


@dataclass
class ResolvedPipeline:
    """A PipelineConfig with every default and reference resolved."""

    tracking_camera: CameraInfo
    gesture_camera: CameraInfo | None
    tracking: bool
    model_id: str  # tracking calibration id, or "base"
    model_path: str
    weights: list | None  # None: no positions, only the body joystick
    smoothing: float | None
    extra_cameras: list = field(default_factory=list)  # CameraInfo
    gestures: list = field(default_factory=list)  # names; empty means all
    gesture_model_ids: list = field(default_factory=list)
    gesture_model_paths: list = field(default_factory=list)
    face: bool = True
    pose: bool = True
    broadcast_video: bool = False
    plugins: list = field(default_factory=list)
    joystick: dict | None = None  # the body joystick's settings, if used
    assist: bool = False  # Body assist: leaning offsets the positions
    # What the settings know about the tracking cameras, for the model
    # (camera_uid -> spec, see camera_specs_from_system)
    camera_specs: dict = field(default_factory=dict)

    @property
    def cameras(self):
        """
        Cameras to stream: tracking's, gestures' if different, then the
        extra ones.
        """
        cameras = {}
        for camera in [
            self.tracking_camera,
            self.gesture_camera,
            *self.extra_cameras,
        ]:
            if camera is not None:
                cameras.setdefault(camera.camera_uid, camera)
        return list(cameras.values())

    @property
    def tracking_cameras(self):
        """Cameras whose estimates make the position (not extra ones)."""
        extra = {c.camera_uid for c in self.extra_cameras}
        extra -= {self.tracking_camera.camera_uid}
        if self.gesture_camera is not None:
            extra -= {self.gesture_camera.camera_uid}
        return [c for c in self.cameras if c.camera_uid not in extra]

    @property
    def gestures_enabled(self):
        return bool(self.gesture_model_paths)

    def instance_kwargs(self):
        """Keyword arguments for ServerInstance."""
        if self.smoothing is None:
            adaptive_thresh = None  # the filter's default
        else:
            adaptive_thresh = self.smoothing or False  # 0 disables
        if self.gestures_enabled:
            gesture_kwargs = dict(
                model_paths=list(self.gesture_model_paths),
                gestures=list(self.gestures),
            )
        else:
            gesture_kwargs = False
        filter_kwargs = dict(
            mixer_kwargs=dict(
                weights=None if self.weights is None else list(self.weights),
                adaptive_thresh=adaptive_thresh,
            ),
        )
        lean_landmarks = None
        if self.joystick is not None:
            joystick = dict(self.joystick)
            lean_landmarks = joystick.pop("landmarks")
            joystick.pop("assist")
            filter_kwargs["joystick_kwargs"] = joystick
            if self.assist:
                filter_kwargs["assist_kwargs"] = dict(
                    sensitivity=joystick["sensitivity"]
                )
        return dict(
            cameras=self.cameras,
            landmark_kwargs=dict(face=self.face, pose=self.pose),
            inference_kwargs=dict(
                model_path=self.model_path,
                cameras=[c.camera_uid for c in self.tracking_cameras],
                camera_specs=dict(self.camera_specs),
                filter_kwargs=filter_kwargs,
                positions=self.weights is not None,
                lean_landmarks=lean_landmarks,
                gesture_kwargs=gesture_kwargs,
            ),
            broadcast_video=self.broadcast_video,
            plugins=list(self.plugins) or None,
        )


def _find(spec, cameras, what):
    try:
        return find_camera(spec, cameras=cameras)
    except ValueError:
        raise PipelineError(f"{what} not connected: {spec}")


def resolve_pipeline(config, registry, settings=None, cameras=None):
    """
    Resolve a PipelineConfig. Cameras default to those connected; settings
    supply the default camera and each camera's active models.
    """
    if cameras is None:
        cameras = list_opencv_cameras()
    if not cameras:
        raise PipelineError("No cameras connected")

    # Tracking camera: the config's, else the settings' default, else first
    spec = config.camera
    if spec is None and settings is not None:
        spec = settings.tracking.camera
    if spec is None:
        tracking_camera = cameras[0]
    else:
        tracking_camera = _find(spec, cameras, "Camera")

    # Tracking model
    tracking = config.tracking
    model_id = tracking.model if tracking.enabled else BASE_MODEL_ID
    if model_id is None:
        info = registry.active(
            "tracking", tracking_camera.camera_uid, settings
        )
        if info is None:
            logger.warning(
                "No calibration for camera %s; using the base model",
                tracking_camera.name,
            )
            model_id = BASE_MODEL_ID
        else:
            model_id = info.id
    if model_id == BASE_MODEL_ID:
        model_path = get_base_model_path()
    else:
        try:
            model_path = registry.path("tracking", model_id)
        except KeyError as e:
            raise PipelineError(str(e))

    # Custom weights override the mode, so they always mix positions without
    # the joystick (as calibration needs). Body assist only applies to modes
    # with positions.
    mode = track_mode(tracking.mode)
    weights = tracking.weights or mode.weights
    weights = None if weights is None else list(weights)
    joystick = None
    assist = False
    if tracking.weights is None:
        assist = tracking.joystick.assist and weights is not None
        if mode.joystick or assist:
            what = "Body assist" if assist else f"The {mode.label} mode"
            joystick = tracking.joystick.model_dump()
            if joystick["landmarks"] == "face":
                if not config.face:
                    raise PipelineError(f"{what} needs face landmarking")
            elif not config.pose:
                raise PipelineError(f"{what} needs pose landmarking")

    # Gestures
    gesture_camera = None
    gesture_ids, gesture_paths = [], []
    gestures = config.gestures
    reported = gestures.gestures  # None: every trained gesture
    if gestures.enabled and reported != []:
        if gestures.camera is None:
            gesture_camera = tracking_camera
        else:
            gesture_camera = _find(gestures.camera, cameras, "Gesture camera")
        if gestures.models is None:
            info = registry.active(
                "gesture", gesture_camera.camera_uid, settings
            )
            gesture_ids = [info.id] if info else []
        else:
            gesture_ids = list(gestures.models)
        try:
            gesture_paths = [registry.path("gesture", i) for i in gesture_ids]
        except KeyError as e:
            raise PipelineError(str(e))
        if not gesture_paths:
            logger.warning(
                "No gesture model for camera %s; gestures disabled",
                gesture_camera.name,
            )
            gesture_camera = None

    # Extra cameras that aren't connected are skipped: they're only watched
    extra_cameras = []
    for spec in config.extra_cameras:
        try:
            extra_cameras.append(find_camera(spec, cameras=cameras))
        except ValueError:
            logger.warning("Extra camera not connected: %s", spec)

    resolved = ResolvedPipeline(
        tracking_camera=tracking_camera,
        gesture_camera=gesture_camera,
        extra_cameras=extra_cameras,
        tracking=tracking.enabled,
        model_id=model_id,
        model_path=model_path,
        weights=weights,
        smoothing=tracking.smoothing,
        joystick=joystick,
        assist=assist,
        gestures=[str(g) for g in reported or []],
        gesture_model_ids=gesture_ids,
        gesture_model_paths=gesture_paths,
        face=config.face,
        pose=config.pose,
        broadcast_video=config.broadcast_video,
        plugins=list(config.plugins),
    )
    if settings is not None:
        uids = [c.camera_uid for c in resolved.tracking_cameras]
        resolved.camera_specs = camera_specs_from_system(
            system_info(settings, uids)
        )
    return resolved
