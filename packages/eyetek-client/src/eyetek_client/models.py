# Generated from api/openapi.json by `just codegen`; do not edit.

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel


class CameraModel(BaseModel):
    index: Annotated[int, Field(title="Index")]
    name: Annotated[str, Field(title="Name")]
    backend_code: Annotated[int, Field(title="Backend Code")]
    backend_name: Annotated[str, Field(title="Backend Name")]
    path: Annotated[str, Field(title="Path")]
    vid: Annotated[int | None, Field(title="Vid")]
    pid: Annotated[int | None, Field(title="Pid")]
    platform_name: Annotated[str, Field(title="Platform Name")]
    camera_uid: Annotated[str, Field(title="Camera Uid")]


class DwellPresetMeta(BaseModel):
    id: Annotated[str, Field(title="Id")]
    label: Annotated[str, Field(title="Label")]
    settings: Annotated[dict[str, Any], Field(title="Settings")]
    default: Annotated[bool, Field(title="Default")] = False


class GestureGroupMeta(BaseModel):
    name: Annotated[str, Field(title="Name")]
    source: Annotated[Literal["face", "pose"], Field(title="Source")]
    gestures: Annotated[list[str], Field(title="Gestures")]
    """
    Mutually exclusive gestures (at most one active).
    """


class GestureMeta(BaseModel):
    name: Annotated[str, Field(title="Name")]
    group: Annotated[str, Field(title="Group")]
    source: Annotated[Literal["face", "pose"], Field(title="Source")]
    trainable: Annotated[bool, Field(title="Trainable")]
    """
    Combined gestures aren't trained; their components are.
    """
    components: Annotated[list[str] | None, Field(title="Components")] = None
    """
    For a combined gesture, the gestures it combines.
    """
    direction: Annotated[
        Literal["up", "down", "left", "right"] | None, Field(title="Direction")
    ] = None
    """
    Direction of the calibration target's sweep.
    """


class GestureSettings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    enabled: Annotated[bool, Field(title="Enabled")] = False
    camera: Annotated[str | None, Field(title="Camera")] = None
    """
    Camera for gestures. Default: the tracking camera.
    """
    gestures: Annotated[
        list[
            Literal[
                "SHOULDER_UP_LEFT",
                "SHOULDER_UP_RIGHT",
                "SHOULDER_UP_BOTH",
                "HEAD_TURN_LEFT",
                "HEAD_TURN_RIGHT",
                "HEAD_NOD_UP",
                "HEAD_NOD_DOWN",
                "HEAD_TILT_LEFT",
                "HEAD_TILT_RIGHT",
                "HEAD_TILT_EITHER",
                "BROWS_UP",
                "BROWS_DOWN",
                "BLINK_LEFT",
                "BLINK_RIGHT",
                "BLINK_EITHER",
                "BLINK_BOTH",
                "PUCKER",
                "SMILE",
                "SMIRK_LEFT",
                "SMIRK_RIGHT",
            ]
        ]
        | None,
        Field(title="Gestures"),
    ] = None
    """
    Gestures to report. Default: every trained gesture.
    """
    models: Annotated[dict[str, str] | None, Field(title="Models")] = None
    """
    Active gesture model id per camera UID.
    """


class Health(BaseModel):
    ok: Annotated[bool, Field(title="Ok")] = True


class Info(BaseModel):
    name: Annotated[str, Field(title="Name")] = "eyetek"
    version: Annotated[str, Field(title="Version")]
    api_version: Annotated[str, Field(title="Api Version")] = "1"
    platform: Annotated[dict[str, Any], Field(title="Platform")]
    device: Annotated[str, Field(title="Device")]
    """
    Torch device used for models.
    """
    public: Annotated[bool, Field(title="Public")]
    """
    Whether the server listens beyond localhost.
    """


class JobInfo(BaseModel):
    id: Annotated[str, Field(title="Id")]
    kind: Annotated[str, Field(title="Kind")]
    state: Annotated[
        Literal["running", "succeeded", "failed", "cancelled"],
        Field(title="State"),
    ] = "running"
    step: Annotated[int | None, Field(title="Step")] = None
    """
    Progress so far.
    """
    total: Annotated[int | None, Field(title="Total")] = None
    """
    Steps in total.
    """
    result: Annotated[dict[str, Any] | None, Field(title="Result")] = None
    error: Annotated[str | None, Field(title="Error")] = None
    created_ms: Annotated[int, Field(title="Created Ms")]
    finished_ms: Annotated[int | None, Field(title="Finished Ms")] = None
    params: Annotated[dict[str, Any] | None, Field(title="Params")] = None


class ModelInfo(BaseModel):
    id: Annotated[str, Field(title="Id")]
    kind: Annotated[Literal["tracking", "gesture"], Field(title="Kind")]
    camera_uid: Annotated[str | None, Field(title="Camera Uid")] = None
    """
    Camera the model was trained for (unknown for tracking calibrations made before the registry existed).
    """
    created_ms: Annotated[int | None, Field(title="Created Ms")] = None
    label: Annotated[str | None, Field(title="Label")] = None
    loss: Annotated[float | None, Field(title="Loss")] = None
    """
    Final training loss (tracking models).
    """
    gestures: Annotated[list[str] | None, Field(title="Gestures")] = None
    """
    Gestures the model was trained on (gesture models).
    """
    usable: Annotated[bool, Field(title="Usable")] = True
    problem: Annotated[str | None, Field(title="Problem")] = None
    """
    Why the model can't be used, if not.
    """
    meta: Annotated[dict[str, Any] | None, Field(title="Meta")] = None
    """
    Other metadata saved with the model (e.g. settings).
    """


class ModelUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    label: Annotated[str | None, Field(title="Label")] = None


class Ports(BaseModel):
    event_sink: Annotated[int | None, Field(title="Event Sink")] = None
    event_pub: Annotated[int | None, Field(title="Event Pub")] = None
    public_events: Annotated[int | None, Field(title="Public Events")] = None
    video: Annotated[int | None, Field(title="Video")] = None


class RecordingInfo(BaseModel):
    id: Annotated[str, Field(title="Id")]
    kind: Annotated[Literal["record", "calib", "gesture"], Field(title="Kind")]
    path: Annotated[str, Field(title="Path")]
    started_ms: Annotated[int, Field(title="Started Ms")]
    stopped_ms: Annotated[int | None, Field(title="Stopped Ms")] = None
    ready: Annotated[bool, Field(title="Ready")] = False
    """
    Whether data has started arriving.
    """
    extra: Annotated[dict[str, Any] | None, Field(title="Extra")] = None


class ScreenInfo(BaseModel):
    """
    The client's screen, as calibration records it (see describe_screen).
    """

    model_config = ConfigDict(
        extra="allow",
    )
    physicalDotsPerInch: Annotated[float, Field(title="Physicaldotsperinch")]
    """
    Pixels per inch, in the client's (CSS) pixels.
    """
    physicalDotsPerInchSource: Annotated[
        str, Field(title="Physicaldotsperinchsource")
    ]
    """
    Where the density came from: client, physical_size, os_physical_dpi, or assumed.
    """
    pxPerCm: Annotated[float, Field(title="Pxpercm")]
    """
    Pixels per cm (from the density).
    """


class SessionInfo(BaseModel):
    owner: Annotated[str, Field(title="Owner")]
    since_ms: Annotated[int, Field(title="Since Ms")]


class StartRecording(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    kind: Annotated[
        Literal["record", "calib", "gesture"], Field(title="Kind")
    ] = "record"
    extra: Annotated[dict[str, Any] | None, Field(title="Extra")] = None
    """
    Context saved with the recording (JSON object).
    """


class TrackModeMeta(BaseModel):
    id: Annotated[str, Field(title="Id")]
    label: Annotated[str, Field(title="Label")]
    weights: Annotated[tuple[float, float, float], Field(title="Weights")]
    default: Annotated[bool, Field(title="Default")] = False


class Weights(RootModel[tuple[float, float, float]]):
    root: Annotated[
        tuple[float, float, float],
        Field(max_length=3, min_length=3, title="Weights"),
    ] = None
    """
    Custom mixer weights (left eye, right eye, head); overrides mode.
    """


class Smoothing(RootModel[float]):
    root: Annotated[float, Field(ge=0.0, title="Smoothing")] = None
    """
    Jitter filter threshold in cm (0 disables). Default: 2.5.
    """


class TrackingConfig(BaseModel):
    """
    Head and eye tracking, which produces the cursor position.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    enabled: Annotated[bool, Field(title="Enabled")] = True
    model: Annotated[str | None, Field(title="Model")] = None
    """
    Tracking calibration id, or "base" for the uncalibrated base model. Default: the camera's active calibration.
    """
    mode: Annotated[
        Literal["head_eyes", "head", "eyes"], Field(title="Mode")
    ] = "head_eyes"
    """
    What moves the cursor: head, eyes, or both.
    """
    weights: Annotated[Weights | None, Field(title="Weights")] = None
    """
    Custom mixer weights (left eye, right eye, head); overrides mode.
    """
    smoothing: Annotated[Smoothing | None, Field(title="Smoothing")] = None
    """
    Jitter filter threshold in cm (0 disables). Default: 2.5.
    """


class Smoothing1(RootModel[float]):
    root: Annotated[float, Field(ge=0.0, title="Smoothing")]


class TrackingSettings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    camera: Annotated[str | None, Field(title="Camera")] = None
    """
    Default camera: UID, name, device path, or index.
    """
    mode: Annotated[
        Literal["head_eyes", "head", "eyes"], Field(title="Mode")
    ] = "head_eyes"
    smoothing: Annotated[Smoothing1 | None, Field(title="Smoothing")] = None
    calibrations: Annotated[
        dict[str, str] | None, Field(title="Calibrations")
    ] = None
    """
    Active tracking calibration id per camera UID.
    """


class ValidationError(BaseModel):
    loc: Annotated[list[str | int], Field(title="Location")]
    msg: Annotated[str, Field(title="Message")]
    type: Annotated[str, Field(title="Error Type")]
    input: Annotated[Any | None, Field(title="Input")] = None
    ctx: Annotated[dict[str, Any] | None, Field(title="Context")] = None


class GestureEvent(BaseModel):
    """
    A gesture started (ACTIVE) or ended (INACTIVE).
    """

    type: Annotated[Literal["gesture"], Field(title="Type")] = "gesture"
    timestamp: Annotated[int, Field(title="Timestamp")]
    gesture: Annotated[str, Field(title="Gesture")]
    state: Annotated[Literal["ACTIVE", "INACTIVE"], Field(title="State")]


class JobEvent(BaseModel):
    """
    A job's progress or state changed.
    """

    type: Annotated[Literal["job"], Field(title="Type")] = "job"
    job: JobInfo


class PositionEvent(BaseModel):
    """
    The fused screen position, in cm from the screen's top-left corner, with
    its estimated variance. `mixed_pos` is what moves the cursor; the
    per-component estimates are included for reference.
    """

    type: Annotated[Literal["position"], Field(title="Type")] = "position"
    timestamp: Annotated[int, Field(title="Timestamp")]
    """
    Capture time of the frame (ms).
    """
    mixed_pos: Annotated[tuple[float, float], Field(title="Mixed Pos")]
    mixed_var: Annotated[tuple[float, float], Field(title="Mixed Var")]
    eye_l_pos: Annotated[tuple[float, float], Field(title="Eye L Pos")]
    eye_l_var: Annotated[tuple[float, float], Field(title="Eye L Var")]
    eye_r_pos: Annotated[tuple[float, float], Field(title="Eye R Pos")]
    eye_r_var: Annotated[tuple[float, float], Field(title="Eye R Var")]
    head_pos: Annotated[tuple[float, float], Field(title="Head Pos")]
    head_var: Annotated[tuple[float, float], Field(title="Head Var")]


class RawGestureEvent(BaseModel):
    """
    A camera's per-frame gesture probability, before discretizing.
    """

    type: Annotated[Literal["raw_gesture"], Field(title="Type")] = (
        "raw_gesture"
    )
    camera: Annotated[str, Field(title="Camera")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    gesture: Annotated[str, Field(title="Gesture")]
    signal: Annotated[float, Field(title="Signal")]
    variance: Annotated[float, Field(title="Variance")]


class RawPositionPartModel(BaseModel):
    screen: Annotated[tuple[float, float], Field(title="Screen")]
    pos: Annotated[tuple[float, float, float], Field(title="Pos")]
    ori: Annotated[tuple[float, float, float], Field(title="Ori")]
    rel_ori: Annotated[tuple[float, float, float], Field(title="Rel Ori")]


class StreamSampleEvent(BaseModel):
    """
    A sample of an external data stream (see StreamSample).
    """

    type: Annotated[Literal["stream"], Field(title="Type")] = "stream"
    name: Annotated[str, Field(title="Name")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    values: Annotated[list[float], Field(title="Values")]


class TargetEventModel(BaseModel):
    """
    An on-screen target (e.g. during calibration), in screen pixels.
    `origin` is the offset of the drawing area on the screen.
    """

    type: Annotated[Literal["target"], Field(title="Type")] = "target"
    timestamp: Annotated[int, Field(title="Timestamp")]
    origin: Annotated[tuple[float, float], Field(title="Origin")]
    coord: Annotated[tuple[float, float], Field(title="Coord")]
    vel: Annotated[tuple[float, float], Field(title="Vel")] = [0.0, 0.0]


class GestureConfig(BaseModel):
    """
    Gesture detection.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    enabled: Annotated[bool, Field(title="Enabled")] = False
    camera: Annotated[str | None, Field(title="Camera")] = None
    """
    Camera for gestures. Default: the tracking camera.
    """
    gestures: Annotated[
        list[
            Literal[
                "SHOULDER_UP_LEFT",
                "SHOULDER_UP_RIGHT",
                "SHOULDER_UP_BOTH",
                "HEAD_TURN_LEFT",
                "HEAD_TURN_RIGHT",
                "HEAD_NOD_UP",
                "HEAD_NOD_DOWN",
                "HEAD_TILT_LEFT",
                "HEAD_TILT_RIGHT",
                "HEAD_TILT_EITHER",
                "BROWS_UP",
                "BROWS_DOWN",
                "BLINK_LEFT",
                "BLINK_RIGHT",
                "BLINK_EITHER",
                "BLINK_BOTH",
                "PUCKER",
                "SMILE",
                "SMIRK_LEFT",
                "SMIRK_RIGHT",
            ]
        ]
        | None,
        Field(title="Gestures"),
    ] = None
    """
    Gestures to report. Default: every trained gesture.
    """
    models: Annotated[list[str] | None, Field(title="Models")] = None
    """
    Gesture model ids. Default: each camera's active model.
    """


class HTTPValidationError(BaseModel):
    detail: Annotated[list[ValidationError] | None, Field(title="Detail")] = (
        None
    )


class Meta(BaseModel):
    gestures: Annotated[list[GestureMeta], Field(title="Gestures")]
    gesture_groups: Annotated[
        list[GestureGroupMeta], Field(title="Gesture Groups")
    ]
    track_modes: Annotated[list[TrackModeMeta], Field(title="Track Modes")]
    dwell_presets: Annotated[
        list[DwellPresetMeta], Field(title="Dwell Presets")
    ]


class PipelineConfig(BaseModel):
    """
    What the tracking pipeline should run.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    camera: Annotated[str | None, Field(title="Camera")] = None
    """
    Tracking camera: UID, name, device path, or index. Default: the default camera from the settings, else the first one.
    """
    tracking: TrackingConfig | None = None
    gestures: GestureConfig | None = None
    face: Annotated[bool, Field(title="Face")] = True
    """
    Run face landmarking.
    """
    pose: Annotated[bool, Field(title="Pose")] = True
    """
    Run pose landmarking.
    """
    broadcast_video: Annotated[bool, Field(title="Broadcast Video")] = False
    """
    Publish compressed camera frames (for monitoring).
    """
    plugins: Annotated[list[str] | None, Field(title="Plugins")] = None
    """
    Recorder plugin classes, as import paths.
    """


class PipelineStatus(BaseModel):
    state: Annotated[
        Literal["stopped", "starting", "running", "error"],
        Field(title="State"),
    ] = "stopped"
    error: Annotated[str | None, Field(title="Error")] = None
    config: PipelineConfig | None = None
    started_ms: Annotated[int | None, Field(title="Started Ms")] = None
    cameras: Annotated[list[CameraModel] | None, Field(title="Cameras")] = None
    tracking_camera_uid: Annotated[
        str | None, Field(title="Tracking Camera Uid")
    ] = None
    model_id: Annotated[str | None, Field(title="Model Id")] = None
    """
    Tracking calibration id, or "base".
    """
    gesture_camera_uid: Annotated[
        str | None, Field(title="Gesture Camera Uid")
    ] = None
    gesture_model_ids: Annotated[
        list[str] | None, Field(title="Gesture Model Ids")
    ] = None
    gestures: Annotated[list[str] | None, Field(title="Gestures")] = None


class Settings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    version: Annotated[Literal[1], Field(title="Version")] = 1
    autostart: Annotated[bool, Field(title="Autostart")] = False
    """
    Start the pipeline when the server starts.
    """
    tracking: TrackingSettings | None = None
    gestures: GestureSettings | None = None


class RawPositionEvent(BaseModel):
    """
    A camera's per-frame estimates, before fusing across cameras.
    """

    type: Annotated[Literal["raw_position"], Field(title="Type")] = (
        "raw_position"
    )
    camera: Annotated[str, Field(title="Camera")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    eye_l: RawPositionPartModel
    eye_r: RawPositionPartModel
    head: RawPositionPartModel


class EngineStatus(BaseModel):
    version: Annotated[str, Field(title="Version")]
    time_ms: Annotated[int, Field(title="Time Ms")]
    public: Annotated[bool, Field(title="Public")]
    pipeline: PipelineStatus
    recording: RecordingInfo | None = None
    session: SessionInfo | None = None
    jobs: Annotated[list[JobInfo] | None, Field(title="Jobs")] = None
    """
    Running jobs.
    """
    ports: Ports | None = None


class StatusEvent(BaseModel):
    """
    The server's status changed (sent first on every event stream).
    """

    type: Annotated[Literal["status"], Field(title="Type")] = "status"
    status: EngineStatus
