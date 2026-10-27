import json

import pytest

from pydantic import ValidationError

from eyetek.config import GestureConfig, PipelineConfig, TrackingConfig
from eyetek.settings import Settings, SettingsStore, apply_overrides


# --- PipelineConfig --------------------------------------------------------


def test_defaults():
    config = PipelineConfig()
    assert config.camera is None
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
            tracking=dict(camera="Cam", mode="eyes", smoothing=0),
            gestures=dict(enabled=True, gestures=["SMILE"]),
            extra_cameras=["Side cam"],
        )
    )
    config = settings.pipeline_config()
    assert config.camera == "Cam"
    assert config.tracking.mode == "eyes"
    assert config.tracking.smoothing == 0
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


def test_invalid_file_is_set_aside(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json")
    store = SettingsStore(path)
    assert store.get() == Settings()
    assert not path.exists()
    assert len(list(tmp_path.glob("settings.json.invalid-*"))) == 1
