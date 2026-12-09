"""
Persistent user settings: the defaults Eyetek runs with (cameras, tracking
mode, gestures), which calibration or gesture model is active per camera,
and what's known about the physical setup (the screen's size, each camera's
field of view). Stored as JSON in the app directory.

Profiles let several people (or setups) share one machine: each profile has
its own tracking, gesture and mouse settings, while the physical setup,
extra cameras and startup belong to the machine, and all profiles share
them.
Exactly one profile is active, the Default one unless chosen otherwise; the
settings are the machine's plus the active profile's. The Default profile's
settings live in the settings file, with the machine's; each other profile
has a file in the profiles folder.

Each file has a version. Older ones are updated when saved, keeping a copy
of the old file for older Eyeteks (e.g. `settings.json.v3`). Eyetek won't
load a file from a newer version, or save over one: that would lose what
the newer Eyetek saved.
"""

import contextlib
import json
import logging
import os
import re
import shutil
import threading
import time
import unicodedata

from typing import Literal

from pydantic import (
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from . import __version__
from .common import get_app_dir
from .config import (
    GestureConfig,
    GestureName,
    JoystickConfig,
    PipelineConfig,
    ResponseModel,
    StrictModel,
    TrackingConfig,
)
from .gestures.types import COMBINED_GESTURES, Gesture
from .mouse import MOUSE_ACTIONS, MouseAction
from .tracking import DEFAULT_TRACK_MODE, TrackModeId


logger = logging.getLogger(__name__)


SETTINGS_FILE_NAME = "settings.json"

SETTINGS_VERSION = 7

PROFILES_DIR_NAME = "profiles"

PROFILE_FILE_VERSION = 6

DEFAULT_PROFILE_ID = "default"
DEFAULT_PROFILE_NAME = "Default"

# The settings each profile has its own of; the rest are the machine's
PROFILE_SECTIONS = ("tracking", "gestures", "mouse")

PROFILE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PROFILE_ID_MAX_LENGTH = 64
PROFILE_NAME_MAX_LENGTH = 100

# Angles of view a webcam can plausibly have, in degrees
FOV_RANGE = (10, 170)

# A CSS hex color, #rrggbb
HEX_COLOR = r"^#[0-9A-Fa-f]{6}$"


class JoystickSettings(JoystickConfig):
    """
    The body joystick, which drives the cursor in the Body tracking mode, and
    offsets it with Body assist in the others.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class TrackingSettings(StrictModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    cameras: list[str] = Field(
        default_factory=list,
        description="Cameras to track with: UIDs, names, device paths, or "
        "indexes. With several, their estimates are combined. Default: "
        "the first camera.",
    )
    mode: TrackModeId = DEFAULT_TRACK_MODE
    smoothing: float | None = Field(default=None, ge=0)
    joystick: JoystickSettings = Field(default_factory=JoystickSettings)
    calibrations: dict[str, str] = Field(
        default_factory=dict,
        description="Active tracking calibration id per camera UID.",
    )


class GestureSettings(StrictModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    enabled: bool = False
    cameras: list[str] = Field(
        default_factory=list,
        description="Cameras to detect gestures with: UIDs, names, device "
        "paths, or indexes. Default: the tracking cameras.",
    )
    gestures: list[GestureName] | None = Field(
        default=None,
        description="Gestures to report: null for every trained gesture, an "
        "empty list for none.",
    )
    models: dict[str, str] = Field(
        default_factory=dict,
        description="Active gesture model id per camera UID.",
    )


def _action_description(action):
    return MOUSE_ACTIONS[action].description


def _gesture_label(gesture):
    """E.g. "Blink either", as the web app names it."""
    return gesture.name.replace("_", " ").capitalize()


class MouseBindings(StrictModel):
    """
    The gesture that triggers each of the mouse's actions, or null for none.
    A gesture triggers at most one action. The actions and what they do are
    listed by /meta (`mouse.actions`).
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    left_click: GestureName | None = Field(
        default=GestureName.PUCKER,
        description=_action_description(MouseAction.LEFT_CLICK),
    )
    double_click: GestureName | None = Field(
        default=GestureName.SMILE,
        description=_action_description(MouseAction.DOUBLE_CLICK),
    )
    right_click: GestureName | None = Field(
        default=GestureName.BLINK_EITHER,
        description=_action_description(MouseAction.RIGHT_CLICK),
    )
    middle_click: GestureName | None = Field(
        default=None,
        description=_action_description(MouseAction.MIDDLE_CLICK),
    )
    scroll: GestureName | None = Field(
        default=None,
        description=_action_description(MouseAction.SCROLL),
    )
    pause: GestureName | None = Field(
        default=GestureName.BROWS_UP,
        description=_action_description(MouseAction.PAUSE),
    )
    settings: GestureName | None = Field(
        default=None,
        description=_action_description(MouseAction.SETTINGS),
    )

    @model_validator(mode="after")
    def _check(self):
        # A combined gesture fires with its parts (e.g. Blink either with
        # Blink left), so it claims them too
        claimed = {}  # gesture -> the bound gesture that claims it
        for name in self.model_dump().values():
            if name is None:
                continue
            gesture = Gesture[name]
            for g in (gesture, *COMBINED_GESTURES.get(gesture, ())):
                other = claimed.get(g)
                if other == gesture:
                    raise ValueError("A gesture can trigger only one action")
                if other is not None:
                    raise ValueError(
                        "A gesture can trigger only one action, and "
                        f"{_gesture_label(other)} fires with "
                        f"{_gesture_label(gesture)}"
                    )
                claimed[g] = gesture
        return self


# One field per action, so that the schema carries each one's default
assert set(MouseBindings.model_fields) == {a.value for a in MouseAction}


class MouseCursorSettings(StrictModel):
    """
    The circle the mouse draws where the user points, with a crosshair at
    its center.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    diameter_mm: float = Field(
        default=25,
        gt=0,
        le=300,
        description="Diameter on the screen, in mm. A click lands within "
        "it, on the likeliest control.",
    )
    opacity: float = Field(
        default=0.35,
        ge=0,
        le=1,
        description="How opaque the circle is, from 0 (invisible) to 1.",
    )
    color: str = Field(
        default="#cd33e6",
        pattern=HEX_COLOR,
        description="The circle's color, as a CSS hex color (#rrggbb).",
    )
    crosshair: bool = Field(
        default=True,
        description="Draw a small crosshair at the circle's center.",
    )

    @field_validator("color")
    @classmethod
    def _lowercase(cls, color):
        return color.lower()


class MouseTargetingSettings(StrictModel):
    """Where a click lands."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    mode: Literal["snap", "exact"] = Field(
        default="snap",
        description="snap: on the likeliest control within the circle (a "
        "button, link or field, found through the system's accessibility "
        "tree, else from the screen's pixels); exact: on the crosshair.",
    )
    zoom: Literal["never", "when_unsure", "always"] = Field(
        default="when_unsure",
        description="When a click first magnifies what's under the circle, "
        "to pick within it: never, when the control is unsure, or always.",
    )
    magnification: float = Field(
        default=3,
        ge=1.5,
        le=8,
        description="How much the zoom magnifies.",
    )


class MouseDwellSettings(StrictModel):
    """Clicking by holding the circle still, as well as with gestures."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    enabled: bool = Field(
        default=False,
        description="Click where the circle stays still for `time_ms`.",
    )
    time_ms: int = Field(
        default=800,
        ge=300,
        le=3000,
        description="How long the circle stays still to click (ms).",
    )
    toolbar: bool = Field(
        default=True,
        description="Show a toolbar of click types (left, double, right, "
        "drag, and dwell clicking off), chosen by dwelling on one, for the "
        "next dwell click.",
    )


class MouseSettings(StrictModel):
    """
    The settings of Eyetek Mouse, a desktop app to come (a separate package,
    built on the API) that moves the system's pointer where the user points
    and clicks with gestures. Each profile has its own.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    bindings: MouseBindings = Field(default_factory=MouseBindings)
    cursor: MouseCursorSettings = Field(default_factory=MouseCursorSettings)
    follow: Literal["always", "click"] = Field(
        default="always",
        description="When the pointer moves: always, following the circle "
        "(so hovering works), or only when a click fires.",
    )
    targeting: MouseTargetingSettings = Field(
        default_factory=MouseTargetingSettings
    )
    monitor: str | None = Field(
        default=None,
        description="The monitor tracking was calibrated on, by name; null "
        "for the main one.",
    )
    lost_after_ms: int = Field(
        default=1000,
        ge=100,
        le=10000,
        description="Without a position for this long (ms), the circle "
        "shows that the face is lost, and clicks are ignored.",
    )
    dwell: MouseDwellSettings = Field(default_factory=MouseDwellSettings)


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

    version: Literal[7] = SETTINGS_VERSION
    autostart: bool = Field(
        default=False,
        description="Start the pipeline when the server starts.",
    )
    tracking: TrackingSettings = Field(default_factory=TrackingSettings)
    gestures: GestureSettings = Field(default_factory=GestureSettings)
    mouse: MouseSettings = Field(default_factory=MouseSettings)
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
            tracking=TrackingConfig(
                cameras=list(self.tracking.cameras),
                mode=self.tracking.mode,
                smoothing=self.tracking.smoothing,
                joystick=JoystickConfig.model_validate(
                    self.tracking.joystick.model_dump()
                ),
            ),
            gestures=GestureConfig(
                enabled=self.gestures.enabled,
                cameras=list(self.gestures.cameras),
                gestures=(
                    None
                    if self.gestures.gestures is None
                    else list(self.gestures.gestures)
                ),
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


def _report_all_as_null(gestures):
    """
    Gesture settings from before null meant every trained gesture, when an
    empty list did (and none couldn't be chosen).
    """
    if isinstance(gestures, dict) and gestures.get("gestures") == []:
        gestures = dict(gestures, gestures=None)
    return gestures


def _cameras_as_list(section):
    """
    A tracking or gestures section from before each role took a list of
    cameras: its one camera becomes the list.
    """
    if isinstance(section, dict) and "camera" in section:
        section = dict(section)
        camera = section.pop("camera")
        section["cameras"] = [camera] if camera else []
    return section


def _camera_lists(data):
    for key in ("tracking", "gestures"):
        if key in data:
            data[key] = _cameras_as_list(data[key])
    return data


def _migrate(data):
    """Settings data from an older version, as the current version."""
    if not isinstance(data, dict):
        return data
    if data.get("version") == 1:
        # Version 2 added screen and cameras, which start unset
        data = dict(data, version=2)
    if data.get("version") == 2 and "gestures" in data:
        data = dict(data, gestures=_report_all_as_null(data["gestures"]))
    if data.get("version") == 2:
        data = dict(data, version=3)
    if data.get("version") == 3:
        # Version 4 added the Body tracking mode and the joystick settings
        data = dict(data, version=4)
    if data.get("version") == 4:
        # Version 5: each role takes a list of cameras
        data = _camera_lists(dict(data, version=5))
    if data.get("version") == 5:
        # Version 6 added the mouse settings
        data = dict(data, version=6)
    if data.get("version") == 6:
        # Version 7 added the mouse's dwell clicking, off
        data = dict(data, version=7)
    return data


def _migrate_profile(data):
    """A profile file from an older version, as the current version."""
    if isinstance(data, dict) and data.get("version") == 1:
        data = dict(data, version=2)
        if "gestures" in data:
            data["gestures"] = _report_all_as_null(data["gestures"])
    if isinstance(data, dict) and data.get("version") == 2:
        # Version 3 added the Body tracking mode and the joystick settings
        data = dict(data, version=3)
    if isinstance(data, dict) and data.get("version") == 3:
        # Version 4: each role takes a list of cameras
        data = _camera_lists(dict(data, version=4))
    if isinstance(data, dict) and data.get("version") == 4:
        # Version 5 added the mouse settings
        data = dict(data, version=5)
    if isinstance(data, dict) and data.get("version") == 5:
        # Version 6 added the mouse's dwell clicking, off
        data = dict(data, version=6)
    return data


# --- Profiles ---------------------------------------------------------------


class ProfileNotFound(KeyError):
    def __str__(self):
        return str(self.args[0]) if self.args else "No such profile"


class ProfileError(ValueError):
    """A profile change that isn't allowed (e.g. a name already in use)."""


class ProfileData(StrictModel):
    """A profile's file: its name, and its own settings."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    version: Literal[6] = PROFILE_FILE_VERSION
    name: str
    tracking: TrackingSettings = Field(default_factory=TrackingSettings)
    gestures: GestureSettings = Field(default_factory=GestureSettings)
    mouse: MouseSettings = Field(default_factory=MouseSettings)


class ProfileInfo(ResponseModel):
    id: str = Field(description='The Default profile\'s is "default".')
    name: str
    active: bool = Field(
        default=False, description="Whether it's the active profile."
    )


def profile_id_from_name(name, taken=()):
    """A free profile id made from a name, e.g. "Alex B." -> "alex-b"."""
    ascii_name = (
        unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    )
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    base = base[:PROFILE_ID_MAX_LENGTH].strip("-") or "profile"
    taken = set(taken) | {DEFAULT_PROFILE_ID}
    profile_id, n = base, 2
    while profile_id in taken:
        suffix = f"-{n}"
        profile_id = base[: PROFILE_ID_MAX_LENGTH - len(suffix)] + suffix
        n += 1
    return profile_id


def _check_profile_name(name):
    name = (name or "").strip()
    if not name:
        raise ProfileError("A profile needs a name")
    if len(name) > PROFILE_NAME_MAX_LENGTH:
        raise ProfileError(
            f"Profile names are at most {PROFILE_NAME_MAX_LENGTH} characters"
        )
    return name


class SettingsTooNew(Exception):
    """
    A settings or profile file from a newer Eyetek, which this one can't
    read. It's left as it is, for the Eyeteks that can.
    """

    def __init__(self, path, version, supported):
        self.path = path
        self.version = version
        self.supported = supported
        message = (
            f"{path} is from a newer Eyetek (version {version}; Eyetek "
            f"{__version__} reads up to version {supported}), so it's left "
            "as it is. Upgrade Eyetek to use it, or "
        )
        # The newest copy this Eyetek reads, kept when the file was updated
        backups = (_backup_path(path, v) for v in range(supported, 0, -1))
        backup = next((b for b in backups if os.path.exists(b)), None)
        if backup:
            message += (
                f"replace it with {os.path.basename(backup)}, its copy from "
                "before it was updated."
            )
        else:
            message += "move it out of the way to start without it."
        super().__init__(message)


def _backup_path(path, version):
    """Where a file's copy from before it was updated from `version` is."""
    return f"{path}.v{version}"


def _version(data):
    """A settings or profile file's version, if it has one."""
    version = data.get("version") if isinstance(data, dict) else None
    return version if type(version) is int else None  # not a bool


def _read_json(path, supported):
    """
    A settings or profile file's data. Raises SettingsTooNew if it's from a
    version newer than `supported`.
    """
    with open(path, "r") as f:
        data = json.load(f)
    version = _version(data)
    if version is not None and version > supported:
        raise SettingsTooNew(path, version, supported)
    return data


def _save_json(path, model):
    """
    Save a settings or profile file. Raises SettingsTooNew instead if the
    file there is from a newer Eyetek (written since it was loaded); over
    an older version's, it keeps a copy of that first.
    """
    try:
        version = _version(_read_json(path, model.version))
    except (OSError, ValueError):
        version = None  # there's none yet, or it's unreadable
    if version is not None and version < model.version:
        shutil.copy2(path, _backup_path(path, version))
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        f.write(model.model_dump_json(indent=2))
    os.replace(tmp, path)  # atomic


def _set_aside(path, error, what):
    """Keep an unreadable file for the user, out of the way."""
    backup = f"{path}.invalid-{int(time.time())}"
    logger.error(
        "Invalid %s %s (%s); moved it to %s", what, path, error, backup
    )
    os.replace(path, backup)


def _renamed_list(specs, mapping):
    out = []
    for spec in specs:
        spec = mapping.get(spec, spec)
        if spec not in out:
            out.append(spec)
    return out


def _renamed_keys(by_uid, mapping):
    out = dict(by_uid)
    for old, new in mapping.items():
        if old in out:
            value = out.pop(old)
            out.setdefault(new, value)  # the new UID's own entry wins
    return out


def rename_camera_uids(settings, mapping):
    """
    The settings with cameras' UIDs renamed, {old UID: new UID}: in the
    camera lists, and the mappings by camera UID. Cameras named otherwise
    (by name, path or index) are left as they are.
    """
    tracking = settings.tracking.model_copy(
        update=dict(
            cameras=_renamed_list(settings.tracking.cameras, mapping),
            calibrations=_renamed_keys(
                settings.tracking.calibrations, mapping
            ),
        )
    )
    gestures = settings.gestures.model_copy(
        update=dict(
            cameras=_renamed_list(settings.gestures.cameras, mapping),
            models=_renamed_keys(settings.gestures.models, mapping),
        )
    )
    return settings.model_copy(
        update=dict(
            tracking=tracking,
            gestures=gestures,
            extra_cameras=_renamed_list(settings.extra_cameras, mapping),
            cameras=_renamed_keys(settings.cameras, mapping),
        ),
        deep=True,
    )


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
    """
    Thread-safe access to the settings: the machine's and the active
    profile's, saved to the settings file and the profile's file. Raises
    SettingsTooNew if one of the files is from a newer Eyetek; invalid ones
    are set aside, and the defaults used instead.

    `on_change`, if set, is called with the new settings whenever the
    settings in use (what get() returns) change: by a save, or because
    another profile became active, also when a change fails after saving
    part of it. It's called from the changing thread, outside the store's
    lock (so it may read or change the settings), and one change at a time,
    in the order they were made.
    """

    def __init__(self, path=None, profiles_dir=None, on_change=None):
        self._path = path or os.path.join(get_app_dir(), SETTINGS_FILE_NAME)
        self._profiles_dir = profiles_dir or os.path.join(
            os.path.dirname(os.path.abspath(self._path)), PROFILES_DIR_NAME
        )
        self._lock = threading.Lock()
        # Held from a change until on_change is told, so that it's told of
        # changes in their order (reentrant: on_change may change them)
        self._notify_lock = threading.RLock()
        self._settings = self._load()  # the settings file's
        self._profiles = self._load_profiles()  # id -> ProfileData
        self._active = DEFAULT_PROFILE_ID
        self.on_change = on_change

    @property
    def path(self):
        return self._path

    @property
    def profiles_dir(self):
        return self._profiles_dir

    # --- Files --------------------------------------------------------------

    def _load(self):
        if not os.path.exists(self._path):
            return Settings()
        try:
            data = _read_json(self._path, SETTINGS_VERSION)
            return Settings.model_validate(_migrate(data))
        except (OSError, ValueError, ValidationError) as e:
            # Start from defaults
            _set_aside(self._path, e, "settings file")
            return Settings()

    def _load_profiles(self):
        profiles = {}
        if not os.path.isdir(self._profiles_dir):
            return profiles
        for file_name in sorted(os.listdir(self._profiles_dir)):
            profile_id, ext = os.path.splitext(file_name)
            if ext != ".json" or not PROFILE_ID_RE.match(profile_id):
                continue
            if profile_id == DEFAULT_PROFILE_ID:
                continue  # the Default profile lives in the settings file
            path = os.path.join(self._profiles_dir, file_name)
            try:
                data = _read_json(path, PROFILE_FILE_VERSION)
                profiles[profile_id] = ProfileData.model_validate(
                    _migrate_profile(data)
                )
            except (OSError, ValueError, ValidationError) as e:
                _set_aside(path, e, "profile file")
        return profiles

    def _profile_path(self, profile_id):
        return os.path.join(self._profiles_dir, f"{profile_id}.json")

    def _save_profile(self, profile_id, data):
        os.makedirs(self._profiles_dir, exist_ok=True)
        _save_json(self._profile_path(profile_id), data)

    # --- Changes ------------------------------------------------------------

    @contextlib.contextmanager
    def _changing(self):
        """
        Around a change, with the lock held: afterwards, once the lock is
        released, tells on_change if the settings in use changed.
        """
        before = after = None
        with self._notify_lock:
            try:
                with self._lock:
                    before = self._settings_of(self._active)
                    try:
                        yield
                    finally:
                        # Also after a failure: part may be saved
                        after = self._settings_of(self._active)
            finally:
                if before is not None and after != before:
                    self._changed(after.model_copy(deep=True))

    def _changed(self, settings):
        if self.on_change is None:
            return
        try:
            self.on_change(settings)
        except Exception:
            # The change is saved; a listener's trouble is its own
            logger.exception("A settings change listener failed")

    # --- Settings -----------------------------------------------------------

    def _settings_of(self, profile_id):
        """The machine's settings with a profile's own."""
        if profile_id == DEFAULT_PROFILE_ID:
            return self._settings
        profile = self._profile(profile_id)
        return self._settings.model_copy(
            update={k: getattr(profile, k) for k in PROFILE_SECTIONS}
        )

    def _store(self, settings, profile_id):
        """
        Save settings: the profile sections as `profile_id`'s, the rest as
        the machine's.
        """
        if profile_id == DEFAULT_PROFILE_ID:
            file_settings = settings
        else:
            own = {k: getattr(settings, k) for k in PROFILE_SECTIONS}
            profile = self._profile(profile_id)
            updated = profile.model_copy(update=own)
            if updated != profile:
                self._save_profile(profile_id, updated)
                self._profiles[profile_id] = updated
            default = {k: getattr(self._settings, k) for k in PROFILE_SECTIONS}
            file_settings = settings.model_copy(update=default)
        if profile_id == DEFAULT_PROFILE_ID or file_settings != self._settings:
            _save_json(self._path, file_settings)
            self._settings = file_settings

    def get(self):
        """The settings: the machine's, with the active profile's."""
        with self._lock:
            return self._settings_of(self._active).model_copy(deep=True)

    def set(self, settings):
        """Replace the settings (the active profile's, and the machine's)."""
        if isinstance(settings, Settings):
            settings = settings.model_copy(deep=True)
        else:
            settings = Settings.model_validate(settings)
        with self._changing():
            self._store(settings, self._active)
            return self._settings_of(self._active).model_copy(deep=True)

    def update(self, patch, profile_id=None):
        """
        Merge a (partial) dict into the settings and save them. Tracking,
        gesture and mouse settings go to the active profile, or to
        `profile_id`'s if given. Returns that profile's settings.
        """
        with self._changing():
            profile_id = profile_id or self._active
            data = self._settings_of(profile_id).model_dump(mode="json")
            settings = Settings.model_validate(_merge(data, patch))
            self._store(settings, profile_id)
            return self._settings_of(profile_id).model_copy(deep=True)

    def rename_cameras(self, mapping):
        """
        Rename cameras' UIDs, {old UID: new UID}, in every profile's
        settings and the machine's (see rename_camera_uids). Returns the
        ids of the profiles that changed.
        """
        changed = []
        with self._changing():
            for profile_id in [DEFAULT_PROFILE_ID, *self._profiles]:
                settings = self._settings_of(profile_id)
                renamed = rename_camera_uids(settings, mapping)
                if renamed != settings:
                    self._store(renamed, profile_id)
                    changed.append(profile_id)
        return changed

    def set_active_calibration(self, camera_uid, model_id, profile_id=None):
        patch = {camera_uid: model_id}
        return self.update(dict(tracking=dict(calibrations=patch)), profile_id)

    def set_active_gesture_model(self, camera_uid, model_id, profile_id=None):
        patch = {camera_uid: model_id}
        return self.update(dict(gestures=dict(models=patch)), profile_id)

    # --- Profiles -----------------------------------------------------------

    def _profile(self, profile_id):
        try:
            return self._profiles[profile_id]
        except KeyError:
            raise ProfileNotFound(f"No profile {profile_id!r}") from None

    def _info(self, profile_id):
        if profile_id == DEFAULT_PROFILE_ID:
            name = DEFAULT_PROFILE_NAME
        else:
            name = self._profile(profile_id).name
        return ProfileInfo(
            id=profile_id, name=name, active=profile_id == self._active
        )

    def _check_name_free(self, name, profile_id=None):
        names = {DEFAULT_PROFILE_ID: DEFAULT_PROFILE_NAME}
        names.update((k, v.name) for k, v in self._profiles.items())
        for other_id, other in names.items():
            if other_id != profile_id and other.casefold() == name.casefold():
                raise ProfileError(f"There's already a profile named {other}")

    @property
    def active_profile_id(self):
        return self._active

    def active_profile(self):
        with self._lock:
            return self._info(self._active)

    def profiles(self):
        """Every profile: the Default one first, then the others by name."""
        with self._lock:
            others = sorted(
                self._profiles, key=lambda k: self._profiles[k].name.casefold()
            )
            return [self._info(k) for k in [DEFAULT_PROFILE_ID, *others]]

    def profile(self, profile_id):
        with self._lock:
            return self._info(profile_id)

    def settings_of(self, profile_id):
        """The settings with a profile's own, whether or not it's active."""
        with self._lock:
            return self._settings_of(profile_id).model_copy(deep=True)

    def create_profile(self, name, profile_id=None, copy_from=None):
        """
        Add a profile, with the settings of `copy_from` (default: the
        Default profile's). Its id comes from its name unless given.
        """
        name = _check_profile_name(name)
        with self._lock:
            self._check_name_free(name)
            taken = set(self._profiles)
            if profile_id is None:
                profile_id = profile_id_from_name(name, taken)
            elif (
                not PROFILE_ID_RE.match(profile_id)
                or len(profile_id) > PROFILE_ID_MAX_LENGTH
            ):
                raise ProfileError(
                    "A profile id is lowercase letters and digits in words "
                    f"joined by hyphens, at most {PROFILE_ID_MAX_LENGTH} "
                    "characters"
                )
            elif profile_id == DEFAULT_PROFILE_ID or profile_id in taken:
                raise ProfileError(
                    f"There's already a profile with the id {profile_id!r}"
                )
            source = self._settings_of(copy_from or DEFAULT_PROFILE_ID)
            data = ProfileData(
                name=name,
                **{
                    k: getattr(source, k).model_copy(deep=True)
                    for k in PROFILE_SECTIONS
                },
            )
            self._save_profile(profile_id, data)
            self._profiles[profile_id] = data
            logger.info("Created profile %s (%s)", profile_id, name)
            return self._info(profile_id)

    def rename_profile(self, profile_id, name):
        name = _check_profile_name(name)
        with self._lock:
            if profile_id == DEFAULT_PROFILE_ID:
                raise ProfileError("The Default profile can't be renamed")
            profile = self._profile(profile_id)
            self._check_name_free(name, profile_id)
            updated = profile.model_copy(update=dict(name=name))
            self._save_profile(profile_id, updated)
            self._profiles[profile_id] = updated
            return self._info(profile_id)

    def delete_profile(self, profile_id):
        """Delete a profile; if it's the active one, Default becomes so."""
        with self._changing():
            if profile_id == DEFAULT_PROFILE_ID:
                raise ProfileError("The Default profile can't be deleted")
            self._profile(profile_id)  # raises if there's none
            path = self._profile_path(profile_id)
            if os.path.exists(path):
                os.remove(path)
            del self._profiles[profile_id]
            if self._active == profile_id:
                self._active = DEFAULT_PROFILE_ID
            logger.info("Deleted profile %s", profile_id)

    def activate(self, profile_id):
        """Make a profile the active one."""
        with self._changing():
            if profile_id != DEFAULT_PROFILE_ID:
                self._profile(profile_id)  # raises if there's none
            self._active = profile_id
            return self._info(profile_id)
