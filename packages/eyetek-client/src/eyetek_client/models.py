# Generated from api/openapi.json by `just codegen`; do not edit.

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel


class CameraFov(BaseModel):
    """
    A camera's angles of view, at the frame size they were measured at.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    resolution: Annotated[tuple[int, int], Field(title="Resolution")]
    """
    Frame width and height, in pixels.
    """
    degrees: Annotated[tuple[float, float], Field(title="Degrees")]
    """
    Horizontal and vertical angles of view, in degrees.
    """
    source: Annotated[Literal["chessboard", "manual"], Field(title="Source")]
    """
    How they were found: measured with a chessboard, or entered.
    """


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


class CameraSettings(BaseModel):
    """
    What's known about one camera. Only facts about the camera itself:
    which models it's used with live elsewhere, since a model may combine
    several cameras.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    fov: CameraFov | None
    """
    Angles of view; unset if unknown.
    """
    built_in: Annotated[bool | None, Field(title="Built In")]
    """
    Built into the screen (e.g. a laptop's), so it never moves relative to it; unset if unknown.
    """


class CreateProfile(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(title="Name")]
    """
    Shown in the web app; unique.
    """
    id: Annotated[str | None, Field(title="Id")] = None
    """
    Lowercase letters and digits, in words joined by hyphens. Default: made from the name.
    """
    copy_from: Annotated[str | None, Field(title="Copy From")] = None
    """
    The profile whose settings the new one starts with. Default: the Default profile.
    """


class DwellPresetMeta(BaseModel):
    id: Annotated[str, Field(title="Id")]
    label: Annotated[str, Field(title="Label")]
    settings: Annotated[dict[str, Any], Field(title="Settings")]
    default: Annotated[bool, Field(title="Default")]


class GestureCalibrationDefaults(BaseModel):
    repeat: Annotated[int, Field(title="Repeat")]
    """
    Sweeps per recording.
    """
    pause_dur: Annotated[float, Field(title="Pause Dur")]
    """
    Seconds of countdown before each sweep, on average.
    """
    gest_dur: Annotated[float, Field(title="Gest Dur")]
    """
    Seconds per sweep, out and back.
    """
    countdown: Annotated[float, Field(title="Countdown")]
    """
    Extra seconds before the first.
    """
    pause_jitter: Annotated[float, Field(title="Pause Jitter")]
    """
    Each pause is scaled by a random factor within 1 ± this, so that the rhythm can't be anticipated.
    """
    fullscreen: Annotated[bool, Field(title="Fullscreen")]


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
    components: Annotated[list[str], Field(title="Components")]
    """
    For a combined gesture, the gestures it combines.
    """
    direction: Annotated[
        Literal["up", "down", "left", "right"] | None, Field(title="Direction")
    ]
    """
    Direction of the calibration target's sweep.
    """
    instruction: Annotated[str | None, Field(title="Instruction")]
    """
    What to do as the calibration target sweeps out (undone as it returns), e.g. "Smile broadly".
    """


class GestureRecording(BaseModel):
    gesture: Annotated[str, Field(title="Gesture")]
    id: Annotated[str, Field(title="Id")]
    """
    The recording's folder name.
    """
    created_ms: Annotated[int | None, Field(title="Created Ms")]
    trained: Annotated[bool, Field(title="Trained")]
    """
    Whether the camera's active gesture model was trained on this recording.
    """


class GestureSettings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    enabled: Annotated[bool, Field(title="Enabled")]
    cameras: Annotated[list[str], Field(title="Cameras")]
    """
    Cameras to detect gestures with: UIDs, names, device paths, or indexes. Default: the tracking cameras.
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
    ]
    """
    Gestures to report: null for every trained gesture, an empty list for none.
    """
    models: Annotated[dict[str, str], Field(title="Models")]
    """
    Active gesture model id per camera UID.
    """


class Health(BaseModel):
    ok: Annotated[bool, Field(title="Ok")]


class Info(BaseModel):
    name: Annotated[str, Field(title="Name")]
    version: Annotated[str, Field(title="Version")]
    api_version: Annotated[str, Field(title="Api Version")]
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
    ]
    step: Annotated[int | None, Field(title="Step")]
    """
    Progress so far.
    """
    total: Annotated[int | None, Field(title="Total")]
    """
    Steps in total.
    """
    result: Annotated[dict[str, Any] | None, Field(title="Result")]
    error: Annotated[str | None, Field(title="Error")]
    created_ms: Annotated[int, Field(title="Created Ms")]
    finished_ms: Annotated[int | None, Field(title="Finished Ms")]
    params: Annotated[dict[str, Any], Field(title="Params")]


class Sensitivity(RootModel[float]):
    root: Annotated[float, Field(gt=0.0, title="Sensitivity")]
    """
    Velocity per degree of lean beyond the dead zone (see the joystick event); with Body assist, it also sets how far the lean offsets the cursor. Default: 0.1.
    """


class Deadzone(RootModel[float]):
    root: Annotated[float, Field(ge=0.0, title="Deadzone")]
    """
    Degrees of lean from the resting posture that don't move the cursor. Default: 3.
    """


class JoystickConfig(BaseModel):
    """
    The body joystick, which drives the cursor in the Body tracking mode, and
    offsets it with Body assist in the others.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    sensitivity: Annotated[Sensitivity | None, Field(title="Sensitivity")] = (
        None
    )
    """
    Velocity per degree of lean beyond the dead zone (see the joystick event); with Body assist, it also sets how far the lean offsets the cursor. Default: 0.1.
    """
    deadzone: Annotated[Deadzone | None, Field(title="Deadzone")] = None
    """
    Degrees of lean from the resting posture that don't move the cursor. Default: 3.
    """
    invert_y: Annotated[bool, Field(title="Invert Y")] = False
    """
    Leaning forward moves the cursor down instead of up.
    """
    landmarks: Annotated[
        Literal["face", "head", "head_shoulders", "shoulders"],
        Field(title="Landmarks"),
    ] = "face"
    """
    What measures the lean: the head's pose, from face landmarking (face), or pose landmarks: the head's, the head's and shoulders', or the shoulders'.
    """
    assist: Annotated[bool, Field(title="Assist")] = False
    """
    Body assist: in the tracking modes with positions (head, eyes), leaning offsets the cursor from where they put it, the farther the more, up to a few cm (6 at the default sensitivity, and in proportion to it).
    """


class JoystickSettings(BaseModel):
    """
    The body joystick, which drives the cursor in the Body tracking mode, and
    offsets it with Body assist in the others.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    sensitivity: Annotated[Sensitivity | None, Field(title="Sensitivity")]
    """
    Velocity per degree of lean beyond the dead zone (see the joystick event); with Body assist, it also sets how far the lean offsets the cursor. Default: 0.1.
    """
    deadzone: Annotated[Deadzone | None, Field(title="Deadzone")]
    """
    Degrees of lean from the resting posture that don't move the cursor. Default: 3.
    """
    invert_y: Annotated[bool, Field(title="Invert Y")]
    """
    Leaning forward moves the cursor down instead of up.
    """
    landmarks: Annotated[
        Literal["face", "head", "head_shoulders", "shoulders"],
        Field(title="Landmarks"),
    ]
    """
    What measures the lean: the head's pose, from face landmarking (face), or pose landmarks: the head's, the head's and shoulders', or the shoulders'.
    """
    assist: Annotated[bool, Field(title="Assist")]
    """
    Body assist: in the tracking modes with positions (head, eyes), leaning offsets the cursor from where they put it, the farther the more, up to a few cm (6 at the default sensitivity, and in proportion to it).
    """


class ModelInfo(BaseModel):
    id: Annotated[str, Field(title="Id")]
    kind: Annotated[Literal["tracking", "gesture"], Field(title="Kind")]
    camera_uid: Annotated[str | None, Field(title="Camera Uid")]
    """
    Camera the model was trained for (unknown for tracking calibrations made before the registry existed).
    """
    created_ms: Annotated[int | None, Field(title="Created Ms")]
    label: Annotated[str | None, Field(title="Label")]
    loss: Annotated[float | None, Field(title="Loss")]
    """
    Final training loss (tracking models).
    """
    gestures: Annotated[list[str], Field(title="Gestures")]
    """
    Gestures the model was trained on (gesture models).
    """
    recordings: Annotated[dict[str, str], Field(title="Recordings")]
    """
    The recording (folder name) each gesture was trained on (gesture models).
    """
    usable: Annotated[bool, Field(title="Usable")]
    problem: Annotated[str | None, Field(title="Problem")]
    """
    Why the model can't be used, if not.
    """
    meta: Annotated[dict[str, Any], Field(title="Meta")]
    """
    Other metadata saved with the model (e.g. settings).
    """


class ModelUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    label: Annotated[str | None, Field(title="Label")] = None


class MouseActionMeta(BaseModel):
    """
    An action of Eyetek Mouse that a gesture can trigger.
    """

    id: Annotated[
        Literal[
            "left_click",
            "double_click",
            "right_click",
            "middle_click",
            "scroll",
            "pause",
            "settings",
        ],
        Field(title="MouseAction"),
    ]
    """
    What a gesture can trigger.
    """
    label: Annotated[str, Field(title="Label")]
    description: Annotated[str, Field(title="Description")]
    kind: Annotated[Literal["click", "hold", "special"], Field(title="Kind")]
    """
    click: fires when the gesture starts; hold: lasts as long as the gesture does (a button stays down, so a short gesture clicks and a long one drags); special: controls the mouse itself.
    """


class MouseBindings(BaseModel):
    """
    The gesture that triggers each of the mouse's actions, or null for none.
    A gesture triggers at most one action. The actions and what they do are
    listed by /meta (`mouse.actions`).
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    left_click: (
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
        | None
    )
    """
    The left button is down while the gesture lasts: a short gesture clicks, a long one drags.
    """
    double_click: (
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
        | None
    )
    """
    Two left clicks where you point.
    """
    right_click: (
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
        | None
    )
    """
    The right button is down while the gesture lasts.
    """
    middle_click: (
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
        | None
    )
    """
    The middle button is down while the gesture lasts.
    """
    scroll: (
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
        | None
    )
    """
    While the gesture lasts, looking above or below where it started scrolls up or down.
    """
    pause: (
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
        | None
    )
    """
    Stops the mouse from moving and clicking until the gesture is made again. Held, it opens the mouse's menu.
    """
    settings: (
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
        | None
    )
    """
    Opens the mouse's settings in the web app. The menu offers them too.
    """


class MouseCursorSettings(BaseModel):
    """
    The circle the mouse draws where the user points, with a crosshair at
    its center.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    diameter_mm: Annotated[float, Field(gt=0.0, le=300.0, title="Diameter Mm")]
    """
    Diameter on the screen, in mm. A click lands within it, on the likeliest control.
    """
    opacity: Annotated[float, Field(ge=0.0, le=1.0, title="Opacity")]
    """
    How opaque the circle is, from 0 (invisible) to 1.
    """
    color: Annotated[str, Field(pattern="^#[0-9A-Fa-f]{6}$", title="Color")]
    """
    The circle's color, as a CSS hex color (#rrggbb).
    """
    crosshair: Annotated[bool, Field(title="Crosshair")]
    """
    Draw a small crosshair at the circle's center.
    """


class MouseDwellSettings(BaseModel):
    """
    Clicking by holding the circle still, as well as with gestures.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    enabled: Annotated[bool, Field(title="Enabled")]
    """
    Click where the circle stays still for `time_ms`.
    """
    time_ms: Annotated[int, Field(ge=300, le=3000, title="Time Ms")]
    """
    How long the circle stays still to click (ms).
    """
    toolbar: Annotated[bool, Field(title="Toolbar")]
    """
    Show a toolbar of click types (left, double, right, drag, and dwell clicking off), chosen by dwelling on one, for the next dwell click.
    """


class MouseTargetingSettings(BaseModel):
    """
    Where a click lands.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    mode: Annotated[Literal["snap", "exact"], Field(title="Mode")]
    """
    snap: on the likeliest control within the circle (a button, link or field, found through the system's accessibility tree, else from the screen's pixels); exact: on the crosshair.
    """
    zoom: Annotated[
        Literal["never", "when_unsure", "always"], Field(title="Zoom")
    ]
    """
    When a click first magnifies what's under the circle, to pick within it: never, when the control is unsure, or always.
    """
    magnification: Annotated[
        float, Field(ge=1.5, le=8.0, title="Magnification")
    ]
    """
    How much the zoom magnifies.
    """


class Ports(BaseModel):
    event_sink: Annotated[int, Field(title="Event Sink")]
    event_pub: Annotated[int, Field(title="Event Pub")]
    public_events: Annotated[int, Field(title="Public Events")]
    video: Annotated[int, Field(title="Video")]


class ProfileInfo(BaseModel):
    id: Annotated[str, Field(title="Id")]
    """
    The Default profile's is "default".
    """
    name: Annotated[str, Field(title="Name")]
    active: Annotated[bool, Field(title="Active")]
    """
    Whether it's the active profile.
    """


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(title="Name")]


class Range(BaseModel):
    min: Annotated[float, Field(title="Min")]
    max: Annotated[float, Field(title="Max")]


class RecordingInfo(BaseModel):
    id: Annotated[str, Field(title="Id")]
    kind: Annotated[Literal["record", "calib", "gesture"], Field(title="Kind")]
    path: Annotated[str, Field(title="Path")]
    started_ms: Annotated[int, Field(title="Started Ms")]
    stopped_ms: Annotated[int | None, Field(title="Stopped Ms")]
    ready: Annotated[bool, Field(title="Ready")]
    """
    Whether data has started arriving.
    """
    extra: Annotated[dict[str, Any] | None, Field(title="Extra")]


class SizeMm(RootModel[tuple[float, float]]):
    root: Annotated[
        tuple[float, float], Field(max_length=2, min_length=2, title="Size Mm")
    ]
    """
    Width and height of the screen's picture, in mm.
    """


class ScreenSettings(BaseModel):
    """
    The screen the user looks at, which calibration targets are shown on.
    Unset until measured or entered; recordings then say it's unknown.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    size_mm: Annotated[SizeMm | None, Field(title="Size Mm")]
    """
    Width and height of the screen's picture, in mm.
    """
    source: Annotated[
        Literal["diagonal", "card", "manual"] | None, Field(title="Source")
    ]
    """
    How the size was found: from the diagonal, by matching a card's size on screen, or entered.
    """


class SessionInfo(BaseModel):
    owner: Annotated[str, Field(title="Owner")]
    since_ms: Annotated[int, Field(title="Since Ms")]


class StartPipeline(BaseModel):
    """
    Starting the pipeline from the settings. A field left out keeps the
    running pipeline's (null clears it); stopping clears both.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    overrides: Annotated[dict[str, Any] | None, Field(title="Overrides")] = (
        None
    )
    """
    A partial settings object (its tracking and gestures parts), merged into the saved settings for this run only. In the calibrations and models maps, null drops the saved choice for a camera, so it uses its newest model.
    """
    client: Annotated[str | None, Field(title="Client")] = None
    """
    Who is starting the pipeline (e.g. an app and its user), shown in the status.
    """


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
    plugins: Annotated[list[str] | None, Field(title="Plugins")] = None
    """
    Recorder plugin classes, as import paths, that add data to the recording. Default: the pipeline's plugins.
    """


class TargetRecordingDefaults(BaseModel):
    """
    The target recording session's default settings.
    """

    rows: Annotated[int, Field(title="Rows")]
    """
    Grid rows the targets are spread over.
    """
    cols: Annotated[int, Field(title="Cols")]
    """
    Grid columns.
    """
    repeat: Annotated[int, Field(title="Repeat")]
    """
    Rounds: targets per grid cell.
    """
    dwell: Annotated[float, Field(title="Dwell")]
    """
    Seconds each target holds still.
    """
    transit: Annotated[float, Field(title="Transit")]
    """
    Seconds it moves to the next.
    """
    countdown: Annotated[float, Field(title="Countdown")]
    """
    Seconds before the first.
    """
    randomize: Annotated[bool, Field(title="Randomize")]
    """
    Targets anywhere in their cell, in random order; else at the cells' centers, in order.
    """
    fullscreen: Annotated[bool, Field(title="Fullscreen")]


class TargetRecordingMeta(BaseModel):
    """
    The target recording session's settings: defaults and limits.
    """

    defaults: TargetRecordingDefaults
    limits: Annotated[dict[str, Range], Field(title="Limits")]
    """
    What the session accepts, per setting.
    """


class Weights(RootModel[tuple[float, float, float]]):
    root: Annotated[
        tuple[float, float, float],
        Field(max_length=3, min_length=3, title="Weights"),
    ]
    """
    Mixer weights (left eye, right eye, head); null if the mode has no positions: joystick events alone move the cursor.
    """


class TrackModeMeta(BaseModel):
    id: Annotated[str, Field(title="Id")]
    label: Annotated[str, Field(title="Label")]
    weights: Annotated[Weights | None, Field(title="Weights")]
    """
    Mixer weights (left eye, right eye, head); null if the mode has no positions: joystick events alone move the cursor.
    """
    joystick: Annotated[bool, Field(title="Joystick")]
    """
    Whether the mode uses the body joystick.
    """
    default: Annotated[bool, Field(title="Default")]


class TrackingCalibrationDefaults(BaseModel):
    repeat: Annotated[int, Field(title="Repeat")]
    """
    Rounds of targets.
    """
    dwell_preset: Annotated[str, Field(title="Dwell Preset")]
    fullscreen: Annotated[bool, Field(title="Fullscreen")]


class TrackingCalibrationMeta(BaseModel):
    """
    The tracking calibration session's settings: defaults and limits.
    """

    defaults: TrackingCalibrationDefaults
    limits: Annotated[dict[str, Range], Field(title="Limits")]
    """
    What the session accepts, per setting.
    """


class Weights1(RootModel[tuple[float, float, float]]):
    root: Annotated[
        tuple[float, float, float],
        Field(max_length=3, min_length=3, title="Weights"),
    ]
    """
    Custom mixer weights (left eye, right eye, head); overrides mode, so the body joystick isn't used.
    """


class Smoothing(RootModel[float]):
    root: Annotated[float, Field(ge=0.0, title="Smoothing")]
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
    cameras: Annotated[list[str] | None, Field(title="Cameras")] = None
    """
    Cameras to track with: UIDs, names, device paths, or indexes. With several, their estimates are combined. Ones not connected are skipped, as long as one is. Default: the settings' tracking cameras, else the first camera.
    """
    model: Annotated[str | None, Field(title="Model")] = None
    """
    Tracking calibration id, or "base" for the uncalibrated base model, for every camera. Default: each camera's active calibration.
    """
    mode: Annotated[
        Literal["head_eyes", "head", "eyes", "body"], Field(title="Mode")
    ] = "head_eyes"
    """
    What moves the cursor: head, eyes, both, or leaning the body.
    """
    weights: Annotated[Weights1 | None, Field(title="Weights")] = None
    """
    Custom mixer weights (left eye, right eye, head); overrides mode, so the body joystick isn't used.
    """
    smoothing: Annotated[Smoothing | None, Field(title="Smoothing")] = None
    """
    Jitter filter threshold in cm (0 disables). Default: 2.5.
    """
    joystick: JoystickConfig | None = None


class Smoothing1(RootModel[float]):
    root: Annotated[float, Field(ge=0.0, title="Smoothing")]


class TrackingSettings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    cameras: Annotated[list[str], Field(title="Cameras")]
    """
    Cameras to track with: UIDs, names, device paths, or indexes. With several, their estimates are combined. Default: the first camera.
    """
    mode: Annotated[
        Literal["head_eyes", "head", "eyes", "body"], Field(title="Mode")
    ]
    smoothing: Annotated[Smoothing1 | None, Field(title="Smoothing")]
    joystick: JoystickSettings
    calibrations: Annotated[dict[str, str], Field(title="Calibrations")]
    """
    Active tracking calibration id per camera UID.
    """


class TrainGestures(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    activate: Annotated[bool, Field(title="Activate")] = True
    """
    Make the new model the camera's active one.
    """
    label: Annotated[str | None, Field(title="Label")] = None
    """
    A label for the new model.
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

    type: Annotated[Literal["gesture"], Field(title="Type")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    gesture: Annotated[str, Field(title="Gesture")]
    state: Annotated[Literal["ACTIVE", "INACTIVE"], Field(title="State")]


class JobEvent(BaseModel):
    """
    A job's progress or state changed.
    """

    type: Annotated[Literal["job"], Field(title="Type")]
    job: JobInfo


class JoystickEvent(BaseModel):
    """
    A joystick along the screen's axes (x right, y down). `velocity` has its
    dead zone and sensitivity applied: zero within the dead zone. It has no
    units: each app picks how fast velocity 1 moves its cursor (the web app:
    half its window's shorter side per second), and integrates it into a
    position itself. Sent for each camera frame while the joystick is
    tracked (`body`: leaning, in the Body tracking mode or with Body
    assist), and once at rest when it's lost while moving.
    """

    type: Annotated[Literal["joystick"], Field(title="Type")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    """
    Capture time of the frame (ms).
    """
    joystick: Annotated[Literal["body"], Field(title="Joystick")]
    """
    What drives it.
    """
    angle: Annotated[tuple[float, float], Field(title="Angle")]
    """
    How far it's pushed from rest, in degrees, before the dead zone; what an angle is depends on the joystick (`body`: the lean from the resting posture).
    """
    velocity: Annotated[tuple[float, float], Field(title="Velocity")]
    active: Annotated[bool, Field(title="Active")]
    """
    Whether it's outside the dead zone.
    """


class PositionEvent(BaseModel):
    """
    The fused screen position, in cm from the screen's top-left corner, with
    its estimated variance. `mixed_pos` is what moves the cursor; the
    per-component estimates are included for reference. Not sent in
    tracking modes without positions (Body), where joystick events move the
    cursor instead.
    """

    type: Annotated[Literal["position"], Field(title="Type")]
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

    type: Annotated[Literal["raw_gesture"], Field(title="Type")]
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

    type: Annotated[Literal["stream"], Field(title="Type")]
    name: Annotated[str, Field(title="Name")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    values: Annotated[list[float], Field(title="Values")]


class TargetEventModel(BaseModel):
    """
    An on-screen target (e.g. during calibration), in screen pixels.
    `origin` is the offset of the drawing area on the screen.
    """

    type: Annotated[Literal["target"], Field(title="Type")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    origin: Annotated[tuple[float, float], Field(title="Origin")]
    coord: Annotated[tuple[float, float], Field(title="Coord")]
    vel: Annotated[tuple[float, float], Field(title="Vel")]


class CameraGestures(BaseModel):
    camera_uid: Annotated[str, Field(title="Camera Uid")]
    model: ModelInfo | None
    """
    The camera's active gesture model.
    """
    recordings: Annotated[list[GestureRecording], Field(title="Recordings")]
    """
    The newest recording of each gesture, which the next training uses.
    """


class GestureCalibrationMeta(BaseModel):
    """
    The gesture calibration session's settings: defaults and limits.
    """

    defaults: GestureCalibrationDefaults
    limits: Annotated[dict[str, Range], Field(title="Limits")]
    """
    What the session accepts, per setting.
    """


class GestureConfig(BaseModel):
    """
    Gesture detection.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    enabled: Annotated[bool, Field(title="Enabled")] = False
    cameras: Annotated[list[str] | None, Field(title="Cameras")] = None
    """
    Cameras to detect gestures with: UIDs, names, device paths, or indexes. Ones not connected are skipped. Default: the tracking cameras.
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
    Gestures to report: null for every trained gesture, an empty list for none.
    """
    models: Annotated[list[str] | None, Field(title="Models")] = None
    """
    Gesture model ids. Default: each camera's active model.
    """


class HTTPValidationError(BaseModel):
    detail: Annotated[list[ValidationError] | None, Field(title="Detail")] = (
        None
    )


class MouseSettings(BaseModel):
    """
    The settings of Eyetek Mouse, a desktop app to come (a separate package,
    built on the API) that moves the system's pointer where the user points
    and clicks with gestures. Each profile has its own.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    bindings: MouseBindings
    cursor: MouseCursorSettings
    follow: Annotated[Literal["always", "click"], Field(title="Follow")]
    """
    When the pointer moves: always, following the circle (so hovering works), or only when a click fires.
    """
    targeting: MouseTargetingSettings
    monitor: Annotated[str | None, Field(title="Monitor")]
    """
    The monitor tracking was calibrated on, by name; null for the main one.
    """
    lost_after_ms: Annotated[
        int, Field(ge=100, le=10000, title="Lost After Ms")
    ]
    """
    Without a position for this long (ms), the circle shows that the face is lost, and clicks are ignored.
    """
    dwell: MouseDwellSettings


class PipelineConfig(BaseModel):
    """
    What the tracking pipeline should run.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    tracking: TrackingConfig | None = None
    gestures: GestureConfig | None = None
    extra_cameras: Annotated[
        list[str] | None, Field(title="Extra Cameras")
    ] = None
    """
    More cameras to stream while tracking runs, e.g. to watch or record them: UIDs, names, device paths, or indexes. They don't affect tracking or gestures.
    """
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
    ]
    error: Annotated[str | None, Field(title="Error")]
    config: PipelineConfig | None
    started_ms: Annotated[int | None, Field(title="Started Ms")]
    cameras: Annotated[list[CameraModel], Field(title="Cameras")]
    """
    Every camera streaming.
    """
    tracking_cameras: Annotated[list[str], Field(title="Tracking Cameras")]
    """
    UIDs of the cameras tracking with, whose estimates are combined.
    """
    models: Annotated[dict[str, str], Field(title="Models")]
    """
    Tracking calibration id, or "base", per tracking camera UID.
    """
    gesture_cameras: Annotated[list[str], Field(title="Gesture Cameras")]
    """
    UIDs of the cameras detecting gestures.
    """
    gesture_model_ids: Annotated[list[str], Field(title="Gesture Model Ids")]
    gestures: Annotated[list[str], Field(title="Gestures")]
    overrides: Annotated[dict[str, Any] | None, Field(title="Overrides")]
    """
    Settings overrides the pipeline runs with, on top of the saved settings (only what they change; same shape as the settings). Null: the saved settings as they are.
    """
    client: Annotated[str | None, Field(title="Client")]
    """
    Who started the pipeline, as they named themselves when starting it (e.g. an app and its user).
    """


class Settings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    version: Annotated[Literal[7], Field(title="Version")]
    autostart: Annotated[bool, Field(title="Autostart")]
    """
    Start the pipeline when the server starts.
    """
    tracking: TrackingSettings
    gestures: GestureSettings
    mouse: MouseSettings
    extra_cameras: Annotated[list[str], Field(title="Extra Cameras")]
    """
    More cameras to stream while tracking runs, e.g. to watch or record them: UIDs, names, device paths, or indexes. They don't affect tracking or gestures.
    """
    screen: ScreenSettings
    cameras: Annotated[dict[str, CameraSettings], Field(title="Cameras")]
    """
    What's known about each camera, by camera UID.
    """


class RawPositionEvent(BaseModel):
    """
    A camera's per-frame estimates, before fusing across cameras.
    """

    type: Annotated[Literal["raw_position"], Field(title="Type")]
    camera: Annotated[str, Field(title="Camera")]
    timestamp: Annotated[int, Field(title="Timestamp")]
    eye_l: RawPositionPartModel
    eye_r: RawPositionPartModel
    head: RawPositionPartModel


class SettingsEvent(BaseModel):
    """
    The settings in use changed: the machine's, with the active profile's,
    as GET /settings returns them. Sent when the saved settings change, and
    when another profile becomes active; and first on an event stream that
    asks for settings events.
    """

    type: Annotated[Literal["settings"], Field(title="Type")]
    settings: Settings


class EngineStatus(BaseModel):
    version: Annotated[str, Field(title="Version")]
    time_ms: Annotated[int, Field(title="Time Ms")]
    public: Annotated[bool, Field(title="Public")]
    pipeline: PipelineStatus
    profile: ProfileInfo
    """
    The active profile, whose settings are in use.
    """
    recording: RecordingInfo | None
    session: SessionInfo | None
    jobs: Annotated[list[JobInfo], Field(title="Jobs")]
    """
    Running jobs.
    """
    ports: Ports


class MouseMeta(BaseModel):
    """
    What the mouse settings (`mouse`) can hold: the actions a gesture can
    trigger (the fields of `bindings`), and the defaults.
    """

    actions: Annotated[list[MouseActionMeta], Field(title="Actions")]
    defaults: MouseSettings


class StatusEvent(BaseModel):
    """
    The server's status changed (sent first on an event stream that asks
    for status events, as the default types do).
    """

    type: Annotated[Literal["status"], Field(title="Type")]
    status: EngineStatus


class Meta(BaseModel):
    gestures: Annotated[list[GestureMeta], Field(title="Gestures")]
    gesture_groups: Annotated[
        list[GestureGroupMeta], Field(title="Gesture Groups")
    ]
    track_modes: Annotated[list[TrackModeMeta], Field(title="Track Modes")]
    dwell_presets: Annotated[
        list[DwellPresetMeta], Field(title="Dwell Presets")
    ]
    tracking_calibration: TrackingCalibrationMeta
    gesture_calibration: GestureCalibrationMeta
    target_recording: TargetRecordingMeta
    mouse: MouseMeta
