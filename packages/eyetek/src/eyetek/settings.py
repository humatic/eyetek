"""
Persistent user settings: the defaults Eyetek runs with (camera, tracking
mode, gestures), which calibration or gesture model is active per camera,
and what's known about the physical setup (the screen's size, each camera's
field of view). Stored as JSON in the app directory.
"""

import json
import logging
import os
import threading
import time

from typing import Literal

from pydantic import ConfigDict, Field, ValidationError, model_validator

from .common import get_app_dir
from .config import (
    GestureConfig,
    GestureName,
    PipelineConfig,
    StrictModel,
    TrackingConfig,
)
from .tracking import DEFAULT_TRACK_MODE, TrackModeId


logger = logging.getLogger(__name__)


SETTINGS_FILE_NAME = "settings.json"

SETTINGS_VERSION = 2

# Angles of view a webcam can plausibly have, in degrees
FOV_RANGE = (10, 170)


class TrackingSettings(StrictModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    camera: str | None = Field(
        default=None,
        description="Default camera: UID, name, device path, or index.",
    )
    mode: TrackModeId = DEFAULT_TRACK_MODE
    smoothing: float | None = Field(default=None, ge=0)
    calibrations: dict[str, str] = Field(
        default_factory=dict,
        description="Active tracking calibration id per camera UID.",
    )


class GestureSettings(StrictModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    enabled: bool = False
    camera: str | None = Field(
        default=None,
        description="Camera for gestures. Default: the tracking camera.",
    )
    gestures: list[GestureName] = Field(
        default_factory=list,
        description="Gestures to report. Default: every trained gesture.",
    )
    models: dict[str, str] = Field(
        default_factory=dict,
        description="Active gesture model id per camera UID.",
    )


class ScreenSettings(StrictModel):
    """
    The screen the user looks at, which calibration targets are shown on.
    Unset until measured or entered; recordings then say it's unknown.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    size_mm: tuple[float, float] | None = Field(
        default=None,
        description="Width and height of the screen's picture, in mm.",
    )
    source: Literal["diagonal", "card", "manual"] | None = Field(
        default=None,
        description="How the size was found: from the diagonal, by "
        "matching a card's size on screen, or entered.",
    )

    @model_validator(mode="after")
    def _check(self):
        if (self.size_mm is None) != (self.source is None):
            raise ValueError("size_mm and source are set together")
        if self.size_mm and min(self.size_mm) <= 0:
            raise ValueError("size_mm must be positive")
        return self


class CameraFov(StrictModel):
    """A camera's angles of view, at the frame size they were measured at."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    resolution: tuple[int, int] = Field(
        description="Frame width and height, in pixels.",
    )
    degrees: tuple[float, float] = Field(
        description="Horizontal and vertical angles of view, in degrees.",
    )
    source: Literal["chessboard", "manual"] = Field(
        description="How they were found: measured with a chessboard, or "
        "entered.",
    )

    @model_validator(mode="after")
    def _check(self):
        if min(self.resolution) <= 0:
            raise ValueError("resolution must be positive")
        low, high = FOV_RANGE
        if not all(low <= d <= high for d in self.degrees):
            raise ValueError(f"degrees must be within {low}-{high}")
        return self


class CameraSettings(StrictModel):
    """
    What's known about one camera. Only facts about the camera itself:
    which models it's used with live elsewhere, since a model may combine
    several cameras.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    fov: CameraFov | None = Field(
        default=None, description="Angles of view; unset if unknown."
    )
    built_in: bool | None = Field(
        default=None,
        description="Built into the screen (e.g. a laptop's), so it never "
        "moves relative to it; unset if unknown.",
    )


class Settings(StrictModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    version: Literal[2] = SETTINGS_VERSION
    autostart: bool = Field(
        default=False,
        description="Start the pipeline when the server starts.",
    )
    tracking: TrackingSettings = Field(default_factory=TrackingSettings)
    gestures: GestureSettings = Field(default_factory=GestureSettings)
    extra_cameras: list[str] = Field(
        default_factory=list,
        description="More cameras to stream while tracking runs, e.g. to "
        "watch or record them: UIDs, names, device paths, or indexes. They "
        "don't affect tracking or gestures.",
    )
    screen: ScreenSettings = Field(default_factory=ScreenSettings)
    cameras: dict[str, CameraSettings] = Field(
        default_factory=dict,
        description="What's known about each camera, by camera UID.",
    )

    def pipeline_config(self):
        """The pipeline these settings describe."""
        return PipelineConfig(
            camera=self.tracking.camera,
            tracking=TrackingConfig(
                mode=self.tracking.mode,
                smoothing=self.tracking.smoothing,
            ),
            gestures=GestureConfig(
                enabled=self.gestures.enabled,
                camera=self.gestures.camera,
                gestures=list(self.gestures.gestures),
            ),
            extra_cameras=list(self.extra_cameras),
        )


class SettingsOverrides(StrictModel):
    """
    The parts of the settings that overrides may change: a partial
    settings object, as PATCH /settings takes.
    """

    tracking: dict | None = None
    gestures: dict | None = None


def apply_overrides(settings, overrides):
    """
    The settings with `overrides` (a partial settings dict) merged in, for
    one run of the pipeline; the saved settings don't change. Raises
    ValidationError if the overrides are invalid.
    """
    if not overrides:
        return settings.model_copy(deep=True)
    patch = SettingsOverrides.model_validate(overrides)
    patch = patch.model_dump(exclude_unset=True, exclude_none=True)
    data = _merge(settings.model_dump(mode="json"), patch)
    return Settings.model_validate(data)


# Mappings by camera UID, whose entries a None value in a patch removes
_REMOVABLE = ("calibrations", "models", "cameras")


def _merge(base, patch):
    """
    Recursively merge a patch dict into a base dict. In mappings by camera
    UID (calibrations, models, cameras), a None value removes the entry.
    """
    out = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            merged = _merge(out[key], value)
            if key in _REMOVABLE:
                merged = {k: v for k, v in merged.items() if v is not None}
            out[key] = merged
        else:
            out[key] = value
    return out


def _migrate(data):
    """Settings data from an older version, as the current version."""
    if isinstance(data, dict) and data.get("version") == 1:
        # Version 2 added screen and cameras, which start unset
        data = dict(data, version=2)
    return data


def system_info(settings, camera_uids):
    """
    What's known about the physical setup, for a recording: the screen and
    the given cameras. Unknown values are null, so that a recording made
    without them says so.
    """
    cameras = {
        uid: settings.cameras.get(uid, CameraSettings()).model_dump(
            mode="json"
        )
        for uid in camera_uids
    }
    return dict(
        screen=settings.screen.model_dump(mode="json"), cameras=cameras
    )


class SettingsStore:
    """Thread-safe access to the settings file."""

    def __init__(self, path=None):
        self._path = path or os.path.join(get_app_dir(), SETTINGS_FILE_NAME)
        self._lock = threading.Lock()
        self._settings = self._load()

    @property
    def path(self):
        return self._path

    def _load(self):
        if not os.path.exists(self._path):
            return Settings()
        try:
            with open(self._path, "r") as f:
                return Settings.model_validate(_migrate(json.load(f)))
        except (OSError, ValueError, ValidationError) as e:
            # Keep the unreadable file for the user, and start from defaults
            backup = f"{self._path}.invalid-{int(time.time())}"
            logger.error(
                "Invalid settings file %s (%s); moved it to %s and using "
                "defaults",
                self._path,
                e,
                backup,
            )
            os.replace(self._path, backup)
            return Settings()

    def _save(self, settings):
        tmp = f"{self._path}.tmp"
        with open(tmp, "w") as f:
            f.write(settings.model_dump_json(indent=2))
        os.replace(tmp, self._path)  # atomic

    def get(self):
        with self._lock:
            return self._settings.model_copy(deep=True)

    def set(self, settings):
        if not isinstance(settings, Settings):
            settings = Settings.model_validate(settings)
        with self._lock:
            self._save(settings)
            self._settings = settings
        return settings.model_copy(deep=True)

    def update(self, patch):
        """Merge a (partial) dict into the settings and save them."""
        with self._lock:
            data = _merge(self._settings.model_dump(mode="json"), patch)
            settings = Settings.model_validate(data)
            self._save(settings)
            self._settings = settings
            return settings.model_copy(deep=True)

    def set_active_calibration(self, camera_uid, model_id):
        patch = {camera_uid: model_id}
        return self.update(dict(tracking=dict(calibrations=patch)))

    def set_active_gesture_model(self, camera_uid, model_id):
        patch = {camera_uid: model_id}
        return self.update(dict(gestures=dict(models=patch)))
