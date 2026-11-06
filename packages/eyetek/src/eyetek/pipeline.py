"""
Resolve a PipelineConfig into what the workers need: concrete cameras per
role, model file paths, and the keyword arguments of ServerInstance.
"""

import logging

from dataclasses import dataclass, field

from .assets import get_base_model_path
from .camera import find_camera, list_opencv_cameras
from .camera_specs import camera_specs_from_system
from .gestures import Gesture, get_gesture_group
from .registry import BASE_MODEL_ID
from .settings import system_info
from .tracking import track_mode


logger = logging.getLogger(__name__)


class PipelineError(ValueError):
    """The config can't be run (e.g. its camera isn't connected)."""


@dataclass
class ResolvedPipeline:
    """A PipelineConfig with every default and reference resolved."""

    tracking_cameras: list  # CameraInfo, whose estimates are combined
    tracking: bool
    models: dict  # camera UID -> tracking calibration id, or "base"
    model_paths: dict  # camera UID -> model file
    weights: list | None  # None: no positions, only the body joystick
    smoothing: float | None
    gesture_cameras: list = field(default_factory=list)  # CameraInfo
    extra_cameras: list = field(default_factory=list)  # CameraInfo
    gestures: list = field(default_factory=list)  # names; empty means all
    gesture_model_ids: list = field(default_factory=list)
    gesture_model_paths: list = field(default_factory=list)
    face: bool = True
    pose: bool = True
    # Cameras pose landmarking runs on, when `pose` (UIDs): those whose
    # pose anything uses, so that the others don't pay for it
    pose_cameras: list = field(default_factory=list)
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
        Cameras to stream: tracking's, gestures' if others, then the extra
        ones.
        """
        cameras = {}
        for camera in [
            *self.tracking_cameras,
            *self.gesture_cameras,
            *self.extra_cameras,
        ]:
            cameras.setdefault(camera.camera_uid, camera)
        return list(cameras.values())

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
            landmark_kwargs=dict(
                face=self.face,
                pose=self.pose,
                pose_cameras=list(self.pose_cameras),
            ),
            inference_kwargs=dict(
                model_paths=dict(self.model_paths),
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


def _find_cameras(specs, cameras, what):
    """
    The connected cameras among those specified, in order and without
    repeats. Ones not connected are skipped with a warning; if none is
    connected, PipelineError.
    """
    found = {}
    for spec in specs:
        try:
            camera = find_camera(spec, cameras=cameras)
        except ValueError:
            logger.warning("%s not connected: %s", what, spec)
            continue
        found.setdefault(camera.camera_uid, camera)
    if not found:
        raise PipelineError(f"{what} not connected: {', '.join(specs)}")
    return list(found.values())


def _pose_gestures(registry, model_ids, reported):
    """Whether any gesture that may be reported needs pose landmarks."""
    for model_id in model_ids:
        try:
            trained = registry.get("gesture", model_id).gestures
        except KeyError:
            continue
        for name in trained:
            if reported and name not in reported:
                continue
            try:
                gesture = Gesture[name]
            except KeyError:
                continue
            if get_gesture_group(gesture).source == "pose":
                return True
    return False


def resolve_pipeline(config, registry, settings=None, cameras=None):
    """
    Resolve a PipelineConfig. Cameras default to those connected; settings
    supply the default cameras and each camera's active models.
    """
    if cameras is None:
        cameras = list_opencv_cameras()
    if not cameras:
        raise PipelineError("No cameras connected")

    # Tracking cameras: the config's, else the settings', else the first
    specs = config.tracking.cameras
    if not specs and settings is not None:
        specs = settings.tracking.cameras
    if not specs:
        tracking_cameras = [cameras[0]]
    else:
        tracking_cameras = _find_cameras(specs, cameras, "Camera")

    # Tracking model per camera
    tracking = config.tracking
    models, model_paths = {}, {}
    for camera in tracking_cameras:
        uid = camera.camera_uid
        model_id = tracking.model if tracking.enabled else BASE_MODEL_ID
        if model_id is None:
            info = registry.active("tracking", uid, settings)
            if info is None:
                logger.warning(
                    "No calibration for camera %s; using the base model",
                    camera.name,
                )
                model_id = BASE_MODEL_ID
            else:
                model_id = info.id
        if model_id == BASE_MODEL_ID:
            path = get_base_model_path()
        else:
            try:
                path = registry.path("tracking", model_id)
            except KeyError as e:
                raise PipelineError(str(e))
        models[uid] = model_id
        model_paths[uid] = path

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

    # Gestures: on the gesture cameras (default the tracking ones), with
    # each camera's active model
    gesture_cameras = []
    gesture_ids, gesture_paths = [], []
    gestures = config.gestures
    reported = gestures.gestures  # None: every trained gesture
    if gestures.enabled and reported != []:
        specs = gestures.cameras
        if not specs and settings is not None:
            specs = settings.gestures.cameras
        if not specs:
            gesture_cameras = list(tracking_cameras)
        else:
            try:
                gesture_cameras = _find_cameras(
                    specs, cameras, "Gesture camera"
                )
            except PipelineError as e:
                logger.warning("%s; gestures disabled", e)
        if gestures.models is None:
            for camera in gesture_cameras:
                info = registry.active("gesture", camera.camera_uid, settings)
                if info is None:
                    logger.warning(
                        "No gesture model for camera %s", camera.name
                    )
                else:
                    gesture_ids.append(info.id)
        else:
            gesture_ids = list(gestures.models)
        try:
            gesture_paths = [registry.path("gesture", i) for i in gesture_ids]
        except KeyError as e:
            raise PipelineError(str(e))
        if not gesture_paths:
            if gesture_cameras:
                logger.warning("No gesture model; gestures disabled")
            gesture_cameras = []

    # Extra cameras that aren't connected are skipped: they're only watched
    extra_cameras = []
    for spec in config.extra_cameras:
        try:
            extra_cameras.append(find_camera(spec, cameras=cameras))
        except ValueError:
            logger.warning("Extra camera not connected: %s", spec)

    # Pose landmarking only where something uses it: the body joystick's
    # pose landmarks (tracking cameras), pose gestures (gesture cameras),
    # and watching the extra cameras
    pose_cameras = set()
    if config.pose:
        pose_cameras |= {c.camera_uid for c in extra_cameras}
        if joystick is not None and joystick["landmarks"] != "face":
            pose_cameras |= {c.camera_uid for c in tracking_cameras}
        if gesture_paths and _pose_gestures(
            registry, gesture_ids, [str(g) for g in reported or []]
        ):
            pose_cameras |= {c.camera_uid for c in gesture_cameras}

    resolved = ResolvedPipeline(
        tracking_cameras=tracking_cameras,
        gesture_cameras=gesture_cameras,
        extra_cameras=extra_cameras,
        tracking=tracking.enabled,
        models=models,
        model_paths=model_paths,
        weights=weights,
        smoothing=tracking.smoothing,
        joystick=joystick,
        assist=assist,
        gestures=[str(g) for g in reported or []],
        gesture_model_ids=gesture_ids,
        gesture_model_paths=gesture_paths,
        face=config.face,
        pose=config.pose,
        pose_cameras=sorted(pose_cameras),
        broadcast_video=config.broadcast_video,
        plugins=list(config.plugins),
    )
    if settings is not None:
        uids = [c.camera_uid for c in resolved.tracking_cameras]
        resolved.camera_specs = camera_specs_from_system(
            system_info(settings, uids)
        )
    return resolved
