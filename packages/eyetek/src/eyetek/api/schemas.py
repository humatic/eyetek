"""Request and response models of the HTTP API that live nowhere else."""

import re

from typing import Literal

from pydantic import Field

from ..config import ResponseModel, StrictModel
from ..dwell import DWELL_PRESETS, DWELL_PRESETS_DEFAULT_INDEX
from ..engine import EngineStatus
from ..jobs import JobInfo
from ..gestures import (
    CALIBRATION_DIRECTIONS,
    CALIBRATION_INSTRUCTIONS,
    COMBINED_GESTURES,
    GESTURE_GROUPS,
    Gesture,
    get_gesture_group,
)
from ..mouse import MOUSE_ACTIONS, MouseAction, MouseActionKind
from ..settings import MouseSettings, Settings
from ..tracking import DEFAULT_TRACK_MODE, TRACK_MODES


API_VERSION = "1"


class Health(ResponseModel):
    ok: bool = True


class Info(ResponseModel):
    name: str = "eyetek"
    version: str
    api_version: str = API_VERSION
    platform: dict
    device: str = Field(description="Torch device used for models.")
    public: bool = Field(
        description="Whether the server listens beyond localhost."
    )


class StatusEvent(ResponseModel):
    """
    The server's status changed (sent first on an event stream that asks
    for status events, as the default types do).
    """

    type: Literal["status"] = "status"
    status: EngineStatus


class SettingsEvent(ResponseModel):
    """
    The settings in use changed: the machine's, with the active profile's,
    as GET /settings returns them. Sent when the saved settings change, and
    when another profile becomes active; and first on an event stream that
    asks for settings events.
    """

    type: Literal["settings"] = "settings"
    settings: Settings


class JobEvent(ResponseModel):
    """A job's progress or state changed."""

    type: Literal["job"] = "job"
    job: JobInfo


class StartRecording(StrictModel):
    kind: Literal["record", "calib", "gesture"] = "record"
    extra: dict | None = Field(
        default=None,
        description="Context saved with the recording (JSON object).",
    )
    plugins: list[str] | None = Field(
        default=None,
        description="Recorder plugin classes, as import paths, that add "
        "data to the recording. Default: the pipeline's plugins.",
    )


class StartPipeline(StrictModel):
    """
    Starting the pipeline from the settings. A field left out keeps the
    running pipeline's (null clears it); stopping clears both.
    """

    overrides: dict | None = Field(
        default=None,
        description="A partial settings object (its tracking and gestures "
        "parts), merged into the saved settings for this run only. In the "
        "calibrations and models maps, null drops the saved choice for a "
        "camera, so it uses its newest model.",
    )
    client: str | None = Field(
        default=None,
        description="Who is starting the pipeline (e.g. an app and its "
        "user), shown in the status.",
    )


class TrainGestures(StrictModel):
    activate: bool = Field(
        default=True,
        description="Make the new model the camera's active one.",
    )
    label: str | None = Field(
        default=None, description="A label for the new model."
    )


class ModelUpdate(StrictModel):
    label: str | None = None


class CreateProfile(StrictModel):
    name: str = Field(description="Shown in the web app; unique.")
    id: str | None = Field(
        default=None,
        description="Lowercase letters and digits, in words joined by "
        "hyphens. Default: made from the name.",
    )
    copy_from: str | None = Field(
        default=None,
        description="The profile whose settings the new one starts with. "
        "Default: the Default profile.",
    )


class ProfileUpdate(StrictModel):
    name: str


# --- Metadata --------------------------------------------------------------


class GestureMeta(ResponseModel):
    name: str
    group: str
    source: Literal["face", "pose"]
    trainable: bool = Field(
        description="Combined gestures aren't trained; their components are."
    )
    components: list[str] = Field(
        default_factory=list,
        description="For a combined gesture, the gestures it combines.",
    )
    direction: Literal["up", "down", "left", "right"] | None = Field(
        default=None,
        description="Direction of the calibration target's sweep.",
    )
    instruction: str | None = Field(
        default=None,
        description="What to do as the calibration target sweeps out "
        '(undone as it returns), e.g. "Smile broadly".',
    )


class GestureGroupMeta(ResponseModel):
    name: str
    source: Literal["face", "pose"]
    gestures: list[str] = Field(
        description="Mutually exclusive gestures (at most one active)."
    )


class TrackModeMeta(ResponseModel):
    id: str
    label: str
    weights: tuple[float, float, float] | None = Field(
        description="Mixer weights (left eye, right eye, head); null if the "
        "mode has no positions: joystick events alone move the cursor.",
    )
    joystick: bool = Field(
        default=False,
        description="Whether the mode uses the body joystick.",
    )
    default: bool = False


class DwellPresetMeta(ResponseModel):
    id: str
    label: str
    settings: dict
    default: bool = False


class MouseActionMeta(ResponseModel):
    """An action of Eyetek Mouse that a gesture can trigger."""

    id: MouseAction
    label: str
    description: str
    kind: MouseActionKind = Field(
        description="click: fires when the gesture starts; hold: lasts as "
        "long as the gesture does (a button stays down, so a short gesture "
        "clicks and a long one drags); special: controls the mouse itself."
    )


class MouseMeta(ResponseModel):
    """
    What the mouse settings (`mouse`) can hold: the actions a gesture can
    trigger (the fields of `bindings`), and the defaults.
    """

    actions: list[MouseActionMeta]
    defaults: MouseSettings


class Range(ResponseModel):
    min: float
    max: float


class TrackingCalibrationDefaults(ResponseModel):
    repeat: int = Field(description="Rounds of targets.")
    dwell_preset: str
    fullscreen: bool


class TrackingCalibrationMeta(ResponseModel):
    """The tracking calibration session's settings: defaults and limits."""

    defaults: TrackingCalibrationDefaults
    limits: dict[str, Range] = Field(
        description="What the session accepts, per setting."
    )


class GestureCalibrationDefaults(ResponseModel):
    repeat: int = Field(description="Sweeps per recording.")
    pause_dur: float = Field(
        description="Seconds of countdown before each sweep, on average."
    )
    gest_dur: float = Field(description="Seconds per sweep, out and back.")
    countdown: float = Field(description="Extra seconds before the first.")
    pause_jitter: float = Field(
        description="Each pause is scaled by a random factor within 1 ± "
        "this, so that the rhythm can't be anticipated."
    )
    fullscreen: bool


class GestureCalibrationMeta(ResponseModel):
    """The gesture calibration session's settings: defaults and limits."""

    defaults: GestureCalibrationDefaults
    limits: dict[str, Range] = Field(
        description="What the session accepts, per setting."
    )


class TargetRecordingDefaults(ResponseModel):
    """The target recording session's default settings."""

    rows: int = Field(description="Grid rows the targets are spread over.")
    cols: int = Field(description="Grid columns.")
    repeat: int = Field(description="Rounds: targets per grid cell.")
    dwell: float = Field(description="Seconds each target holds still.")
    transit: float = Field(description="Seconds it moves to the next.")
    countdown: float = Field(description="Seconds before the first.")
    randomize: bool = Field(
        description="Targets anywhere in their cell, in random order; "
        "else at the cells' centers, in order."
    )
    fullscreen: bool


class TargetRecordingMeta(ResponseModel):
    """The target recording session's settings: defaults and limits."""

    defaults: TargetRecordingDefaults
    limits: dict[str, Range] = Field(
        description="What the session accepts, per setting."
    )


class Meta(ResponseModel):
    gestures: list[GestureMeta]
    gesture_groups: list[GestureGroupMeta]
    track_modes: list[TrackModeMeta]
    dwell_presets: list[DwellPresetMeta]
    tracking_calibration: TrackingCalibrationMeta
    gesture_calibration: GestureCalibrationMeta
    target_recording: TargetRecordingMeta
    mouse: MouseMeta


# What calibration sessions accept, and what clients start from
TRACKING_CALIBRATION_LIMITS = dict(repeat=(1, 10))
TRACKING_CALIBRATION_DEFAULTS = dict(
    repeat=1, dwell_preset="default", fullscreen=True
)
GESTURE_CALIBRATION_LIMITS = dict(
    repeat=(1, 50),
    pause_dur=(0.1, 60),
    gest_dur=(0.1, 60),
    countdown=(0, 60),
    pause_jitter=(0, 0.9),
)
GESTURE_CALIBRATION_DEFAULTS = dict(
    repeat=8,
    pause_dur=2.0,
    gest_dur=1.0,
    countdown=3.0,
    pause_jitter=0.2,
    fullscreen=False,
)
TARGET_RECORDING_LIMITS = dict(
    rows=(1, 10),
    cols=(1, 10),
    repeat=(1, 10),
    dwell=(0.5, 30),
    transit=(0.1, 10),
    countdown=(0, 60),
)
TARGET_RECORDING_DEFAULTS = dict(
    rows=3,
    cols=3,
    repeat=1,
    dwell=2.5,
    transit=0.7,
    countdown=3.0,
    randomize=True,
    fullscreen=True,
)


def _ranges(limits):
    return {k: Range(min=low, max=high) for k, (low, high) in limits.items()}


def _slug(label):
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def get_meta():
    gestures = []
    for g in Gesture:
        group = get_gesture_group(g)
        gestures.append(
            GestureMeta(
                name=g.name,
                group=group.name,
                source=group.source,
                trainable=g not in COMBINED_GESTURES,
                components=[c.name for c in COMBINED_GESTURES.get(g, ())],
                direction=CALIBRATION_DIRECTIONS.get(g),
                instruction=CALIBRATION_INSTRUCTIONS.get(g),
            )
        )
    return Meta(
        gestures=gestures,
        gesture_groups=[
            GestureGroupMeta(
                name=group.name,
                source=group.source,
                gestures=[g.name for g in group.gestures],
            )
            for group in GESTURE_GROUPS
        ],
        track_modes=[
            TrackModeMeta(
                id=mode_id,
                label=mode.label,
                weights=mode.weights,
                joystick=mode.joystick,
                default=mode_id == DEFAULT_TRACK_MODE,
            )
            for mode_id, mode in TRACK_MODES.items()
        ],
        dwell_presets=[
            DwellPresetMeta(
                id=_slug(preset["label"]),
                label=preset["label"],
                settings=dict(preset["dwell_kwargs"]),
                default=i == DWELL_PRESETS_DEFAULT_INDEX,
            )
            for i, preset in enumerate(DWELL_PRESETS)
        ],
        tracking_calibration=TrackingCalibrationMeta(
            defaults=TrackingCalibrationDefaults(
                **TRACKING_CALIBRATION_DEFAULTS
            ),
            limits=_ranges(TRACKING_CALIBRATION_LIMITS),
        ),
        gesture_calibration=GestureCalibrationMeta(
            defaults=GestureCalibrationDefaults(
                **GESTURE_CALIBRATION_DEFAULTS
            ),
            limits=_ranges(GESTURE_CALIBRATION_LIMITS),
        ),
        target_recording=TargetRecordingMeta(
            defaults=TargetRecordingDefaults(**TARGET_RECORDING_DEFAULTS),
            limits=_ranges(TARGET_RECORDING_LIMITS),
        ),
        mouse=MouseMeta(
            actions=[
                MouseActionMeta(
                    id=action,
                    label=info.label,
                    description=info.description,
                    kind=info.kind,
                )
                for action, info in MOUSE_ACTIONS.items()
            ],
            defaults=MouseSettings(),
        ),
    )


def get_dwell_preset(preset_id):
    """Dwell settings for a preset id (e.g. "default"); KeyError if none."""
    for preset in get_meta().dwell_presets:
        if preset.id == preset_id:
            return dict(preset.settings)
    raise KeyError(preset_id)
