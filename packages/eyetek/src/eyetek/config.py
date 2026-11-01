"""
Typed configuration for the tracking pipeline.

A PipelineConfig says what should run: which camera, which tracking
calibration and mode, and which gestures. It replaces the nested keyword
dicts (inference_kwargs, filter_kwargs, ...) that the worker classes take;
see pipeline.py for how a config is resolved into those.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import body
from .assist import DEFAULT_SPEED as DEFAULT_ASSIST_SPEED
from .gestures import Gesture
from .tracking import DEFAULT_TRACK_MODE, TrackModeId


# Gesture names as strings, for configs and the API (e.g. "SMILE")
GestureName = StrEnum("GestureName", [(g.name, g.name) for g in Gesture])


class StrictModel(BaseModel):
    """Base for config models: unknown fields are errors, not ignored."""

    model_config = ConfigDict(extra="forbid")


class ResponseModel(BaseModel):
    """
    Base for models the API only sends. Every field is present in a
    response, so the schema marks fields with defaults as required too,
    which makes generated clients' types exact.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class JoystickConfig(StrictModel):
    """
    The body joystick, which drives the cursor in the Body tracking mode, and
    nudges it with Body assist in the others.
    """

    sensitivity: float | None = Field(
        default=None,
        gt=0,
        description="Velocity per degree of lean beyond the dead zone (see "
        "the joystick event). Default: "
        f"{body.DEFAULT_SENSITIVITY:g}.",
    )
    deadzone: float | None = Field(
        default=None,
        ge=0,
        description="Degrees of lean from the resting posture that don't "
        f"move the cursor. Default: {body.DEFAULT_DEADZONE:g}.",
    )
    invert_y: bool = Field(
        default=False,
        description="Leaning forward moves the cursor down instead of up.",
    )
    landmarks: body.LandmarkSetId = Field(
        default=body.DEFAULT_LANDMARKS,
        description="What measures the lean: the head's pose, from face "
        "landmarking (face), or pose landmarks: the head's, the head's and "
        "shoulders', or the shoulders'.",
    )
    assist: bool = Field(
        default=False,
        description="Body assist: in the tracking modes with positions "
        "(head, eyes), leaning nudges the cursor from where they put it, and "
        "the nudge sticks until you look elsewhere.",
    )
    assist_speed: float | None = Field(
        default=None,
        gt=0,
        description="Body assist's cursor speed (cm/s) at velocity 1. "
        f"Default: {DEFAULT_ASSIST_SPEED:g}.",
    )


class TrackingConfig(StrictModel):
    """Head and eye tracking, which produces the cursor position."""

    enabled: bool = True
    model: str | None = Field(
        default=None,
        description='Tracking calibration id, or "base" for the uncalibrated '
        "base model. Default: the camera's active calibration.",
    )
    mode: TrackModeId = Field(
        default=DEFAULT_TRACK_MODE,
        description="What moves the cursor: head, eyes, both, or leaning "
        "the body.",
    )
    weights: tuple[float, float, float] | None = Field(
        default=None,
        description="Custom mixer weights (left eye, right eye, head); "
        "overrides mode, so the body joystick isn't used.",
    )
    smoothing: float | None = Field(
        default=None,
        ge=0,
        description="Jitter filter threshold in cm (0 disables). "
        "Default: 2.5.",
    )
    joystick: JoystickConfig = Field(default_factory=JoystickConfig)

    @field_validator("weights")
    @classmethod
    def _check_weights(cls, weights):
        if weights is not None:
            if any(w < 0 for w in weights) or not any(weights):
                raise ValueError(
                    "weights must be non-negative and not all zero"
                )
        return weights


class GestureConfig(StrictModel):
    """Gesture detection."""

    enabled: bool = False
    camera: str | None = Field(
        default=None,
        description="Camera for gestures. Default: the tracking camera.",
    )
    gestures: list[GestureName] | None = Field(
        default=None,
        description="Gestures to report: null for every trained gesture, an "
        "empty list for none.",
    )
    models: list[str] | None = Field(
        default=None,
        description="Gesture model ids. Default: each camera's active model.",
    )


class PipelineConfig(StrictModel):
    """What the tracking pipeline should run."""

    camera: str | None = Field(
        default=None,
        description="Tracking camera: UID, name, device path, or index. "
        "Default: the default camera from the settings, else the first one.",
    )
    tracking: TrackingConfig = Field(default_factory=TrackingConfig)
    gestures: GestureConfig = Field(default_factory=GestureConfig)
    extra_cameras: list[str] = Field(
        default_factory=list,
        description="More cameras to stream while tracking runs, e.g. to "
        "watch or record them: UIDs, names, device paths, or indexes. They "
        "don't affect tracking or gestures.",
    )
    face: bool = Field(default=True, description="Run face landmarking.")
    pose: bool = Field(default=True, description="Run pose landmarking.")
    broadcast_video: bool = Field(
        default=False,
        description="Publish compressed camera frames (for monitoring).",
    )
    plugins: list[str] = Field(
        default_factory=list,
        description="Recorder plugin classes, as import paths.",
    )
