import json

import pytest

from pydantic import ValidationError

from eyetek.config import GestureConfig, PipelineConfig, TrackingConfig
from eyetek.settings import (
    PROFILE_FILE_VERSION,
    SETTINGS_VERSION,
    MouseSettings,
    ProfileError,
    ProfileNotFound,
    Settings,
    SettingsStore,
    SettingsTooNew,
    apply_overrides,
    profile_id_from_name,
    system_info,
)


# --- PipelineConfig --------------------------------------------------------


def test_defaults():
    config = PipelineConfig()
    assert config.tracking.cameras == [] and config.gestures.cameras == []
    assert config.tracking.enabled and config.tracking.mode == "head_eyes"
    assert not config.gestures.enabled
    assert config.face and config.pose


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        PipelineConfig(cmaera="0")
    with pytest.raises(ValidationError):
        TrackingConfig(mdoe="head")


def test_validation():
    with pytest.raises(ValidationError):
        TrackingConfig(mode="feet")
    with pytest.raises(ValidationError):
        TrackingConfig(weights=(0, 0, 0))
    with pytest.raises(ValidationError):
        TrackingConfig(weights=(1, -1, 0))
    with pytest.raises(ValidationError):
        TrackingConfig(smoothing=-1)
    for joystick in (
        dict(sensitivity=0),
        dict(deadzone=-1),
        dict(landmarks="feet"),
        dict(sensitivty=1),
    ):
        with pytest.raises(ValidationError):
            TrackingConfig(joystick=joystick)
    with pytest.raises(ValidationError):
        GestureConfig(gestures=["WAVE"])


def test_gesture_names_roundtrip_as_strings():
    config = GestureConfig(enabled=True, gestures=["SMILE", "BLINK_BOTH"])
    data = json.loads(config.model_dump_json())
    assert data["gestures"] == ["SMILE", "BLINK_BOTH"]
    assert GestureConfig.model_validate(data) == config


# --- Settings --------------------------------------------------------------


def test_settings_describe_a_pipeline():
    settings = Settings.model_validate(
        dict(
            tracking=dict(cameras=["Cam", "Cam 2"], mode="eyes", smoothing=0),
            gestures=dict(enabled=True, cameras=["Cam"], gestures=["SMILE"]),
            extra_cameras=["Side cam"],
        )
    )
    config = settings.pipeline_config()
    assert config.tracking.cameras == ["Cam", "Cam 2"]
    assert config.gestures.cameras == ["Cam"]
    assert config.tracking.mode == "eyes"
    assert config.tracking.smoothing == 0
    assert config.tracking.joystick == TrackingConfig().joystick
    assert config.gestures.enabled and config.gestures.gestures == ["SMILE"]
    assert config.extra_cameras == ["Side cam"]


def test_store_defaults_and_persistence(tmp_path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    assert store.get() == Settings()
    assert not path.exists()  # nothing written until changed

    store.update(dict(tracking=dict(mode="head")))
    assert SettingsStore(path).get().tracking.mode == "head"


def test_store_update_merges(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.set_active_calibration("cam1", "model_1.pt")
    store.set_active_calibration("cam2", "model_2.pt")
    store.update(dict(tracking=dict(mode="eyes")))
    tracking = store.get().tracking
    assert tracking.mode == "eyes"
    assert tracking.calibrations == {
        "cam1": "model_1.pt",
        "cam2": "model_2.pt",
    }

    # None removes a model id entry
    store.update(dict(tracking=dict(calibrations=dict(cam1=None))))
    assert store.get().tracking.calibrations == {"cam2": "model_2.pt"}


def test_store_rejects_invalid_updates(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    with pytest.raises(ValidationError):
        store.update(dict(tracking=dict(mode="feet")))
    assert store.get() == Settings()


def test_overrides_merge_without_saving(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.set_active_calibration("cam1", "model_1.pt")
    store.set_active_calibration("cam2", "model_2.pt")
    saved = store.get()
    settings = apply_overrides(
        saved,
        dict(
            tracking=dict(mode="head", calibrations=dict(cam1="model_3.pt")),
            gestures=dict(gestures=["SMILE"]),
        ),
    )
    assert settings.tracking.mode == "head"
    assert settings.tracking.calibrations == {
        "cam1": "model_3.pt",
        "cam2": "model_2.pt",
    }
    assert settings.gestures.gestures == ["SMILE"]
    assert store.get() == saved  # the saved settings don't change

    # None drops a saved model choice; no overrides change nothing
    settings = apply_overrides(
        saved, dict(tracking=dict(calibrations=dict(cam1=None)))
    )
    assert settings.tracking.calibrations == {"cam2": "model_2.pt"}
    assert apply_overrides(saved, None) == saved


@pytest.mark.parametrize(
    "overrides",
    [
        dict(tracking=dict(mode="feet")),
        dict(tracking=dict(nope=1)),
        dict(autostart=True),  # only tracking and gestures
    ],
)
def test_invalid_overrides_are_rejected(overrides):
    with pytest.raises(ValidationError):
        apply_overrides(Settings(), overrides)


def test_store_returns_copies(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.get().tracking.calibrations["x"] = "y"
    assert store.get().tracking.calibrations == {}


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        json.dumps(dict(version=0)),
        json.dumps(dict(version=str(SETTINGS_VERSION + 1))),
        json.dumps([dict(version=SETTINGS_VERSION + 1)]),
    ],
)
def test_invalid_file_is_set_aside(tmp_path, text):
    path = tmp_path / "settings.json"
    path.write_text(text)
    store = SettingsStore(path)
    assert store.get() == Settings()
    assert not path.exists()
    assert len(list(tmp_path.glob("settings.json.invalid-*"))) == 1


def test_newer_settings_are_left_as_they_are(tmp_path):
    path = tmp_path / "settings.json"
    newer = SETTINGS_VERSION + 1
    text = json.dumps(dict(version=newer, tracking=dict(mode="new")))
    path.write_text(text)
    with pytest.raises(SettingsTooNew) as e:
        SettingsStore(path)
    message = str(e.value)
    assert message.startswith(f"{path} is from a newer Eyetek")
    assert f"(version {newer};" in message
    assert f"reads up to version {SETTINGS_VERSION})" in message
    assert path.read_text() == text
    assert not list(tmp_path.glob("settings.json.*"))  # nothing set aside

    # Pointing to the copy kept when a newer Eyetek updated it
    backup = f"settings.json.v{SETTINGS_VERSION}"
    (tmp_path / backup).write_text("{}")
    with pytest.raises(SettingsTooNew) as e:
        SettingsStore(path)
    assert f"replace it with {backup}, its copy" in str(e.value)


def test_newer_profiles_are_left_as_they_are(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    newer = PROFILE_FILE_VERSION + 1
    text = json.dumps(dict(version=newer, name="Alex"))
    (profiles / "alex.json").write_text(text)
    (profiles / "ok.json").write_text(json.dumps(dict(name="OK")))
    with pytest.raises(SettingsTooNew) as e:
        SettingsStore(tmp_path / "settings.json")
    message = str(e.value)
    assert message.startswith(f"{profiles / 'alex.json'} is from a newer")
    assert f"(version {newer};" in message
    assert f"reads up to version {PROFILE_FILE_VERSION})" in message
    assert (profiles / "alex.json").read_text() == text
    assert sorted(p.name for p in profiles.iterdir()) == [
        "alex.json",
        "ok.json",
    ]
    assert not (tmp_path / "settings.json").exists()


def test_newer_files_are_never_saved_over(tmp_path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.create_profile("Alex")

    # A newer Eyetek writes them while this one runs
    text = json.dumps(dict(version=SETTINGS_VERSION + 1))
    path.write_text(text)
    profile = tmp_path / "profiles" / "alex.json"
    profile_text = json.dumps(dict(version=PROFILE_FILE_VERSION + 1, name="A"))
    profile.write_text(profile_text)

    for change in (
        lambda: store.update(dict(autostart=True)),
        lambda: store.set(Settings(autostart=True)),
        lambda: store.update(dict(tracking=dict(mode="eyes")), "alex"),
        lambda: store.rename_profile("alex", "Sam"),
    ):
        with pytest.raises(SettingsTooNew):
            change()
    assert path.read_text() == text
    assert profile.read_text() == profile_text
    assert not store.get().autostart
    assert store.profile("alex").name == "Alex"


def test_older_files_are_kept_when_updated(tmp_path):
    path = tmp_path / "settings.json"
    text = json.dumps(dict(version=2, tracking=dict(mode="head")))
    path.write_text(text)
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    profile_text = json.dumps(dict(version=1, name="Alex"))
    (profiles / "alex.json").write_text(profile_text)

    store = SettingsStore(path)
    assert path.read_text() == text  # updated when saved, not loaded
    store.update(dict(autostart=True))
    store.update(dict(tracking=dict(mode="eyes")), "alex")
    assert read_json(path)["version"] == SETTINGS_VERSION
    assert read_json(profiles / "alex.json")["version"] == PROFILE_FILE_VERSION
    assert (tmp_path / "settings.json.v2").read_text() == text
    assert (profiles / "alex.json.v1").read_text() == profile_text

    # Once: later saves are over the current version
    store.update(dict(autostart=False))
    assert [p.name for p in tmp_path.glob("settings.json.*")] == [
        "settings.json.v2"
    ]
    # The copies aren't profiles
    store = SettingsStore(path)
    assert [p.id for p in store.profiles()] == ["default", "alex"]


def test_version_1_settings_are_migrated(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(dict(version=1, tracking=dict(mode="head"))))
    settings = SettingsStore(path).get()
    assert settings.version == SETTINGS_VERSION
    assert settings.tracking.mode == "head"
    assert settings.screen.size_mm is None and settings.cameras == {}


def test_version_2_settings_report_every_gesture_with_null(tmp_path):
    path = tmp_path / "settings.json"
    gestures = dict(enabled=True, gestures=[])  # then: every trained one
    path.write_text(json.dumps(dict(version=2, gestures=gestures)))
    settings = SettingsStore(path).get()
    assert settings.version == SETTINGS_VERSION
    assert settings.gestures.gestures is None
    assert settings.pipeline_config().gestures.gestures is None

    path.write_text(
        json.dumps(dict(version=2, gestures=dict(gestures=["SMILE"])))
    )
    assert SettingsStore(path).get().gestures.gestures == ["SMILE"]

    # Now an empty list reports none
    store = SettingsStore(path)
    store.update(dict(gestures=dict(gestures=[])))
    assert SettingsStore(path).get().gestures.gestures == []
    assert store.get().pipeline_config().gestures.gestures == []


def test_version_3_settings_gain_joystick_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(dict(version=3, tracking=dict(mode="eyes"))))
    store = SettingsStore(path)
    settings = store.get()
    assert settings.version == SETTINGS_VERSION
    assert settings.tracking.mode == "eyes"
    assert settings.tracking.joystick.sensitivity is None

    store.update(dict(tracking=dict(mode="body", joystick=dict(deadzone=4))))
    store.update(dict(tracking=dict(joystick=dict(invert_y=True))))
    joystick = SettingsStore(path).get().tracking.joystick
    assert joystick.deadzone == 4 and joystick.invert_y
    config = store.get().pipeline_config().tracking
    assert config.mode == "body" and config.joystick.deadzone == 4


def test_version_2_profiles_gain_joystick_settings(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    data = dict(version=2, name="Alex", tracking=dict(mode="head"))
    (profiles / "alex.json").write_text(json.dumps(data))
    store = SettingsStore(tmp_path / "settings.json")
    store.activate("alex")
    assert store.get().tracking.mode == "head"
    store.update(dict(tracking=dict(mode="body")))
    saved = json.loads((profiles / "alex.json").read_text())
    assert saved["version"] == PROFILE_FILE_VERSION
    assert saved["tracking"]["mode"] == "body"


def test_version_4_settings_take_camera_lists(tmp_path):
    path = tmp_path / "settings.json"
    data = dict(
        version=4,
        tracking=dict(camera="Cam 1", mode="eyes"),
        gestures=dict(camera=None, enabled=True),
    )
    path.write_text(json.dumps(data))
    settings = SettingsStore(path).get()
    assert settings.version == SETTINGS_VERSION
    assert settings.tracking.cameras == ["Cam 1"]
    assert settings.tracking.mode == "eyes"
    assert settings.gestures.cameras == [] and settings.gestures.enabled

    profiles = tmp_path / "profiles"
    profiles.mkdir()
    data = dict(version=3, name="Alex", gestures=dict(camera="Cam 2"))
    (profiles / "alex.json").write_text(json.dumps(data))
    store = SettingsStore(path)
    store.activate("alex")
    assert store.get().gestures.cameras == ["Cam 2"]
    assert store.get().tracking.cameras == []


def test_version_1_profiles_report_every_gesture_with_null(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    data = dict(version=1, name="Alex", gestures=dict(gestures=[]))
    (profiles / "alex.json").write_text(json.dumps(data))
    store = SettingsStore(tmp_path / "settings.json")
    store.activate("alex")
    assert store.get().gestures.gestures is None


def test_version_5_settings_gain_mouse_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(dict(version=5, tracking=dict(mode="eyes"))))
    store = SettingsStore(path)
    settings = store.get()
    assert settings.version == SETTINGS_VERSION
    assert settings.tracking.mode == "eyes"
    assert settings.mouse == MouseSettings()
    assert settings.mouse.bindings.left_click == "PUCKER"
    assert settings.mouse.cursor.diameter_mm == 25
    store.update(dict(mouse=dict(cursor=dict(diameter_mm=30))))
    assert read_json(path)["version"] == SETTINGS_VERSION
    assert SettingsStore(path).get().mouse.cursor.diameter_mm == 30

    profiles = tmp_path / "profiles"
    profiles.mkdir()
    data = dict(version=4, name="Alex", tracking=dict(mode="head"))
    (profiles / "alex.json").write_text(json.dumps(data))
    store = SettingsStore(path)
    store.activate("alex")
    assert store.get().mouse == MouseSettings()
    assert store.get().tracking.mode == "head"
    store.update(dict(mouse=dict(follow="click")))
    assert read_json(profiles / "alex.json")["version"] == PROFILE_FILE_VERSION
    store = SettingsStore(path)
    store.activate("alex")
    assert store.get().mouse.follow == "click"


def test_version_6_settings_gain_dwell_clicking_off(tmp_path):
    path = tmp_path / "settings.json"
    mouse = dict(follow="click", cursor=dict(diameter_mm=30))
    path.write_text(json.dumps(dict(version=6, mouse=mouse)))
    store = SettingsStore(path)
    settings = store.get()
    assert settings.version == SETTINGS_VERSION == 7
    assert settings.mouse.follow == "click"
    assert settings.mouse.dwell.enabled is False
    assert settings.mouse.dwell.time_ms == 800
    assert settings.mouse.dwell.toolbar is True
    store.update(dict(mouse=dict(dwell=dict(enabled=True, time_ms=1200))))
    assert read_json(path)["version"] == SETTINGS_VERSION
    dwell = SettingsStore(path).get().mouse.dwell
    assert (dwell.enabled, dwell.time_ms) == (True, 1200)
    assert SettingsStore(path).get().mouse.cursor.diameter_mm == 30

    profiles = tmp_path / "profiles"
    profiles.mkdir()
    data = dict(version=5, name="Alex", mouse=dict(follow="click"))
    (profiles / "alex.json").write_text(json.dumps(data))
    store = SettingsStore(path)
    store.activate("alex")
    assert store.get().mouse.dwell.enabled is False
    store.update(dict(mouse=dict(dwell=dict(toolbar=False))))
    assert read_json(profiles / "alex.json")["version"] == PROFILE_FILE_VERSION
    assert PROFILE_FILE_VERSION == 6


def test_dwell_settings_are_checked(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    for bad in (dict(time_ms=100), dict(time_ms=5000), dict(enabled="maybe")):
        with pytest.raises(ValidationError):
            store.update(dict(mouse=dict(dwell=bad)))
    assert store.get().mouse.dwell.time_ms == 800


def test_mouse_settings(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    mouse = store.get().mouse
    assert mouse.bindings.model_dump() == dict(
        left_click="PUCKER",
        double_click="SMILE",
        right_click="BLINK_EITHER",
        middle_click=None,
        scroll=None,
        pause="BROWS_UP",
        settings=None,
    )

    # A null binding stays null (it means no gesture), and colors are
    # normalized to lowercase
    patch = dict(
        bindings=dict(left_click=None, middle_click="PUCKER"),
        cursor=dict(color="#ABCDEF"),
    )
    mouse = store.update(dict(mouse=patch)).mouse
    assert mouse.bindings.left_click is None
    assert mouse.bindings.middle_click == "PUCKER"
    assert mouse.cursor.color == "#abcdef"
    assert SettingsStore(tmp_path / "settings.json").get().mouse == mouse

    # Bindings can trade places in one change; a combined gesture's parts
    # can be bound once it isn't
    swap = dict(left_click="SMILE", double_click="PUCKER", middle_click=None)
    mouse = store.update(dict(mouse=dict(bindings=swap))).mouse
    assert (mouse.bindings.left_click, mouse.bindings.double_click) == (
        "SMILE",
        "PUCKER",
    )
    parts = dict(right_click="BLINK_RIGHT", middle_click="BLINK_LEFT")
    mouse = store.update(dict(mouse=dict(bindings=parts))).mouse
    assert mouse.bindings.middle_click == "BLINK_LEFT"

    # Each profile has its own
    store.create_profile("Alex")
    store.activate("alex")
    assert store.get().mouse == mouse
    store.update(dict(mouse=dict(follow="click")))
    assert store.get().mouse.follow == "click"
    store.activate("default")
    assert store.get().mouse.follow == "always"


@pytest.mark.parametrize(
    "patch",
    [
        dict(bindings=dict(left_click="SMILE")),  # SMILE double-clicks
        # Blink either (right click) fires with Blink left
        dict(bindings=dict(middle_click="BLINK_LEFT")),
        dict(bindings=dict(left_click="WAVE")),
        dict(bindings=dict(nope="SMILE")),
        dict(cursor=dict(diameter_mm=0)),
        dict(cursor=dict(opacity=1.5)),
        dict(cursor=dict(color="purple")),
        dict(cursor=dict(color="#abc")),
        dict(follow="sometimes"),
        dict(targeting=dict(zoom="maybe")),
        dict(targeting=dict(magnification=1)),
        dict(lost_after_ms=0),
    ],
)
def test_invalid_mouse_settings_are_rejected(tmp_path, patch):
    store = SettingsStore(tmp_path / "settings.json")
    with pytest.raises(ValidationError):
        store.update(dict(mouse=patch))
    assert store.get().mouse == MouseSettings()


def test_on_change_tells_about_the_settings_in_use(tmp_path):
    changes = []
    store = SettingsStore(tmp_path / "settings.json", on_change=changes.append)
    store.update(dict(tracking=dict(mode="head", cameras=["Old"])))
    assert [s.tracking.mode for s in changes] == ["head"]
    store.update(dict(tracking=dict(mode="head")))  # nothing changes
    with pytest.raises(ValidationError):
        store.update(dict(tracking=dict(mode="x")))
    assert len(changes) == 1

    # Another profile's own settings aren't in use, but the machine's
    # settings are everyone's
    store.create_profile("Alex")
    store.update(dict(tracking=dict(mode="eyes")), "alex")
    assert len(changes) == 1
    store.update(dict(autostart=True), "alex")
    assert len(changes) == 2 and changes[-1].autostart

    # Another profile becoming active, with other settings; cameras renamed
    store.activate("alex")
    assert len(changes) == 3 and changes[-1].tracking.mode == "eyes"
    store.activate("alex")
    assert len(changes) == 3
    store.rename_cameras({"Old": "New"})
    assert len(changes) == 4 and changes[-1].tracking.cameras == ["New"]
    store.delete_profile("alex")
    assert len(changes) == 5 and changes[-1].tracking.mode == "head"

    # Replacing the settings; another profile with the same settings
    store.set(store.get().model_copy(update=dict(autostart=False)))
    assert len(changes) == 6 and not changes[-1].autostart
    store.set(store.get())
    store.create_profile("Same")
    store.activate("same")
    store.activate("default")
    assert len(changes) == 6

    # The listener gets its own copy, and its trouble is its own
    changes[-1].tracking.mode = "body"
    assert store.get().tracking.mode == "head"
    store.on_change = lambda settings: 1 / 0
    assert (
        store.update(dict(tracking=dict(mode="eyes"))).tracking.mode == "eyes"
    )
    assert store.get().tracking.mode == "eyes"


def test_on_change_may_change_the_settings(tmp_path):
    # It's called outside the store's lock, in the order of the changes
    seen = []
    store = SettingsStore(tmp_path / "settings.json")

    def listener(settings):
        seen.append(settings.tracking.mode)
        if settings.tracking.mode == "head":
            store.update(dict(tracking=dict(smoothing=1.0)))

    store.on_change = listener
    store.update(dict(tracking=dict(mode="head")))
    assert seen == ["head", "head"]
    assert store.get().tracking.smoothing == 1.0


def test_on_change_tells_about_a_change_that_failed_half_way(tmp_path):
    changes = []
    path = tmp_path / "settings.json"
    store = SettingsStore(path, on_change=changes.append)
    store.create_profile("Alex")
    store.activate("alex")
    changes.clear()
    # A newer Eyetek wrote the settings file since: the profile's part of
    # the change is saved, the machine's isn't
    path.write_text(json.dumps(dict(version=SETTINGS_VERSION + 1)))
    with pytest.raises(SettingsTooNew):
        store.update(dict(tracking=dict(mode="head"), autostart=True))
    assert store.get().tracking.mode == "head"
    assert [s.tracking.mode for s in changes] == ["head"]


FOV = dict(resolution=[640, 480], degrees=[54.4, 41.9], source="chessboard")


def test_screen_and_camera_settings(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.update(dict(screen=dict(size_mm=[527, 296], source="diagonal")))
    store.update(dict(cameras=dict(cam1=dict(fov=FOV))))
    store.update(dict(cameras=dict(cam1=dict(built_in=True), cam2={})))
    settings = SettingsStore(tmp_path / "settings.json").get()
    assert settings.screen.size_mm == (527, 296)
    cam1 = settings.cameras["cam1"]
    assert cam1.fov.degrees == (54.4, 41.9) and cam1.built_in is True
    assert settings.cameras["cam2"].fov is None

    # None removes a camera's entry; null values unset its fields
    store.update(dict(cameras=dict(cam2=None, cam1=dict(fov=None))))
    assert list(store.get().cameras) == ["cam1"]
    assert store.get().cameras["cam1"].fov is None


@pytest.mark.parametrize(
    "patch",
    [
        dict(screen=dict(size_mm=[527, 296])),  # without a source
        dict(screen=dict(size_mm=[0, 296], source="manual")),
        dict(cameras=dict(cam1=dict(fov=dict(FOV, degrees=[54, 200])))),
        dict(cameras=dict(cam1=dict(fov=dict(FOV, resolution=[0, 480])))),
    ],
)
def test_invalid_physical_settings_are_rejected(tmp_path, patch):
    store = SettingsStore(tmp_path / "settings.json")
    with pytest.raises(ValidationError):
        store.update(patch)


def test_system_info_marks_unknowns():
    settings = Settings.model_validate(
        dict(cameras=dict(cam1=dict(fov=FOV, built_in=False)))
    )
    info = system_info(settings, ["cam1", "cam2"])
    assert info["screen"] == dict(size_mm=None, source=None)
    assert info["cameras"]["cam1"]["fov"]["degrees"] == [54.4, 41.9]
    assert info["cameras"]["cam2"] == dict(fov=None, built_in=None)


# --- Profiles ---------------------------------------------------------------


def read_json(path):
    with open(path) as f:
        return json.load(f)


def test_profiles_keep_their_own_settings(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.update(dict(tracking=dict(mode="head", cameras=["Cam"])))
    assert store.active_profile().id == "default"

    # A new profile starts with the Default profile's settings
    alex = store.create_profile("Alex")
    assert (alex.id, alex.name, alex.active) == ("alex", "Alex", False)
    store.activate("alex")
    assert store.get().tracking.mode == "head"

    # Its tracking and gesture settings are its own; the rest is shared
    screen = dict(size_mm=[527, 296], source="manual")
    store.update(
        dict(
            tracking=dict(mode="eyes", calibrations=dict(cam1="model_2.pt")),
            gestures=dict(enabled=True),
            screen=screen,
            autostart=True,
        )
    )
    settings = store.get()
    assert settings.tracking.mode == "eyes" and settings.gestures.enabled
    store.activate("default")
    settings = store.get()
    assert settings.tracking.mode == "head"
    assert settings.tracking.calibrations == {}
    assert not settings.gestures.enabled
    assert settings.screen.size_mm == (527, 296) and settings.autostart

    # On disk: the profile's file holds only its own settings
    data = read_json(tmp_path / "profiles" / "alex.json")
    assert data["name"] == "Alex" and data["tracking"]["mode"] == "eyes"
    assert set(data) == {"version", "name", "tracking", "gestures", "mouse"}
    assert read_json(tmp_path / "settings.json")["tracking"]["mode"] == "head"

    # Profiles are there after a restart, with the Default one active
    store = SettingsStore(tmp_path / "settings.json")
    assert [p.id for p in store.profiles()] == ["default", "alex"]
    assert store.get().tracking.mode == "head"
    store.activate("alex")
    assert store.get().tracking.calibrations == {"cam1": "model_2.pt"}
    assert store.get().screen.size_mm == (527, 296)


def test_updates_can_go_to_another_profile(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.create_profile("Alex")
    settings = store.set_active_calibration("cam1", "model_3.pt", "alex")
    assert settings.tracking.calibrations == {"cam1": "model_3.pt"}
    assert store.get().tracking.calibrations == {}  # the active profile's
    assert store.settings_of("alex").tracking.calibrations == {
        "cam1": "model_3.pt"
    }
    store.activate("alex")
    assert store.get().tracking.calibrations == {"cam1": "model_3.pt"}
    with pytest.raises(ProfileNotFound):
        store.set_active_calibration("cam1", "model_3.pt", "nobody")


def test_set_replaces_the_active_profiles_settings(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.create_profile("Alex")
    store.activate("alex")
    settings = store.get()
    settings.tracking.mode = "eyes"
    settings.extra_cameras = ["Side cam"]
    store.set(settings)
    store.activate("default")
    assert store.get().tracking.mode != "eyes"
    assert store.get().extra_cameras == ["Side cam"]


def test_profile_names_and_ids(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    assert store.create_profile("  Zoë B.  ").id == "zoe-b"
    assert store.create_profile("Zoe-B").id == "zoe-b-2"
    assert store.create_profile("Lab", profile_id="lab-1").id == "lab-1"
    assert store.create_profile("!!!").id == "profile"
    assert profile_id_from_name("Default") == "default-2"
    for name in ("", "   ", "zoë b.", "DEFAULT", "x" * 101):
        with pytest.raises(ProfileError):
            store.create_profile(name)
    for profile_id in ("default", "lab-1", "Bad", "a--b", "-a", "a" * 65):
        with pytest.raises(ProfileError):
            store.create_profile("New", profile_id=profile_id)
    with pytest.raises(ProfileNotFound):
        store.create_profile("New", copy_from="nobody")

    assert store.rename_profile("lab-1", "Lab 2").name == "Lab 2"
    assert store.profile("lab-1").name == "Lab 2"
    with pytest.raises(ProfileError):
        store.rename_profile("lab-1", "zoë b.")  # taken
    with pytest.raises(ProfileError):
        store.rename_profile("default", "Mine")
    with pytest.raises(ProfileNotFound):
        store.rename_profile("nobody", "Mine")
    names = [p.name for p in store.profiles()]
    assert names == ["Default", "!!!", "Lab 2", "Zoe-B", "Zoë B."]


def test_new_profiles_copy_another(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.create_profile("Alex")
    store.activate("alex")
    store.update(dict(tracking=dict(mode="eyes")))
    store.create_profile("Sam", copy_from="alex")
    store.create_profile("Kim")  # from the Default profile
    store.activate("sam")
    assert store.get().tracking.mode == "eyes"
    store.activate("kim")
    assert store.get().tracking.mode == "head_eyes"


def test_deleting_the_active_profile_activates_default(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.create_profile("Alex")
    store.activate("alex")
    store.delete_profile("alex")
    assert store.active_profile().id == "default"
    assert not (tmp_path / "profiles" / "alex.json").exists()
    assert [p.id for p in store.profiles()] == ["default"]
    with pytest.raises(ProfileError):
        store.delete_profile("default")
    for call in (store.delete_profile, store.activate, store.profile):
        with pytest.raises(ProfileNotFound):
            call("alex")


def test_invalid_profile_files_are_set_aside(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "broken.json").write_text("{not json")
    (profiles / "odd.json").write_text(json.dumps(dict(name="Odd", x=1)))
    (profiles / "ok.json").write_text(json.dumps(dict(name="OK")))
    (profiles / "Not An Id.json").write_text("{}")  # ignored
    store = SettingsStore(tmp_path / "settings.json")
    assert [p.id for p in store.profiles()] == ["default", "ok"]
    names = {p.name.split(".invalid-")[0] for p in profiles.iterdir()}
    assert names == {"Not An Id.json", "broken.json", "odd.json", "ok.json"}
    assert not (profiles / "broken.json").exists()  # set aside
    assert not (profiles / "odd.json").exists()
