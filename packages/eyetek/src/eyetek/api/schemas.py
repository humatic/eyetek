"""Request and response models of the HTTP API that live nowhere else."""

import re

from typing import Literal

from pydantic import ConfigDict, Field

from ..config import ResponseModel, StrictModel
from ..dwell import DWELL_PRESETS, DWELL_PRESETS_DEFAULT_INDEX
from ..engine import EngineStatus
from ..jobs import JobInfo
from ..gestures import (
    CALIBRATION_DIRECTIONS,
    COMBINED_GESTURES,
    GESTURE_GROUPS,
    Gesture,
    get_gesture_group,
)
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
    """The server's status changed (sent first on every event stream)."""

    type: Literal["status"] = "status"
    status: EngineStatus


class JobEvent(ResponseModel):
    """A job's progress or state changed."""

    type: Literal["job"] = "job"
    job: JobInfo


class ScreenInfo(ResponseModel):
    """The client's screen, as calibration records it (see describe_screen)."""

    model_config = ConfigDict(
        extra="allow", json_schema_serialization_defaults_required=True
    )

    physicalDotsPerInch: float = Field(
        description="Pixels per inch, in the client's (CSS) pixels."
    )
    physicalDotsPerInchSource: str = Field(
        description="Where the density came from: client, physical_size, "
        "os_physical_dpi, or assumed."
    )
    pxPerCm: float = Field(description="Pixels per cm (from the density).")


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


class GestureGroupMeta(ResponseModel):
    name: str
    source: Literal["face", "pose"]
    gestures: list[str] = Field(
        description="Mutually exclusive gestures (at most one active)."
    )


class TrackModeMeta(ResponseModel):
    id: str
    label: str
    weights: tuple[float, float, float]
    default: bool = False


class DwellPresetMeta(ResponseModel):
    id: str
    label: str
    settings: dict
    default: bool = False


class Meta(ResponseModel):
    gestures: list[GestureMeta]
    gesture_groups: list[GestureGroupMeta]
    track_modes: list[TrackModeMeta]
    dwell_presets: list[DwellPresetMeta]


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
    )


def get_dwell_preset(preset_id):
    """Dwell settings for a preset id (e.g. "default"); KeyError if none."""
    for preset in get_meta().dwell_presets:
        if preset.id == preset_id:
            return dict(preset.settings)
    raise KeyError(preset_id)
