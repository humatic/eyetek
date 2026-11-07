"""Client behavior that needs no server."""

from types import SimpleNamespace

import pytest

from eyetek_client import (
    BadRequest,
    Busy,
    EyetekError,
    NotFound,
    PositionEvent,
    Unauthorized,
    parse_event,
    px_per_cm,
)
from eyetek_client._base import (
    DEFAULT_EVENT_TYPES,
    Connection,
    Requests,
    error_for,
)
from eyetek_client.models import ScreenSettings


def test_connection_defaults(monkeypatch):
    monkeypatch.delenv("EYETEK_URL", raising=False)
    monkeypatch.delenv("EYETEK_TOKEN", raising=False)
    conn = Connection.create()
    assert conn.url == "http://127.0.0.1:8080" and conn.headers == {}
    monkeypatch.setenv("EYETEK_URL", "https://pi.local:9000/")
    monkeypatch.setenv("EYETEK_TOKEN", "t")
    conn = Connection.create()
    assert conn.url == "https://pi.local:9000"
    assert conn.headers == {"Authorization": "Bearer t"}
    assert conn.ws_url("/events", types="position") == (
        "wss://pi.local:9000/api/v1/events?types=position"
    )


def test_errors_by_status():
    assert isinstance(error_for(400, "x"), BadRequest)
    assert isinstance(error_for(422, "x"), BadRequest)
    assert isinstance(error_for(401, "x"), Unauthorized)
    assert isinstance(error_for(404, "x"), NotFound)
    assert isinstance(error_for(409, "x"), Busy)
    error = error_for(500, "boom")
    assert type(error) is EyetekError and error.status_code == 500


def test_parse_event():
    event = parse_event(
        dict(
            type="position",
            timestamp=1,
            **{
                k: [1.0, 2.0]
                for k in (
                    "mixed_pos mixed_var eye_l_pos eye_l_var eye_r_pos "
                    "eye_r_var head_pos head_var"
                ).split()
            },
        )
    )
    assert isinstance(event, PositionEvent)
    assert event.mixed_pos == (1.0, 2.0)
    # Settings events must be asked for, as old servers don't know them
    assert "settings" not in DEFAULT_EVENT_TYPES
    # Unknown types (from newer servers) pass through as dicts
    assert parse_event(dict(type="new", x=1)) == dict(type="new", x=1)
    with pytest.raises(EyetekError):
        parse_event(dict(type="error", detail="bad"))


def test_request_bodies_only_send_what_was_set():
    request = Requests.apply(dict(tracking=dict(mode="eyes")))
    assert request.method == "PUT" and request.path == "/pipeline"
    assert request.json() == {"tracking": {"mode": "eyes"}}
    with pytest.raises(ValueError):
        Requests.apply(dict(cmaera="0"))  # typos fail before sending
    # start sends only the options given: left out keeps the server's
    assert Requests.start().json() is None
    assert Requests.start(client="App").json() == {"client": "App"}
    assert Requests.start(None, None).json() == {
        "overrides": None,
        "client": None,
    }
    assert Requests.train_gestures("c", activate=False).json() == {
        "activate": False,
        "label": None,
    }
    assert Requests.create_profile("Alex").json() == {"name": "Alex"}
    request = Requests.create_profile("Alex", "alex-b", copy_from="sam")
    assert request.json() == {
        "name": "Alex",
        "id": "alex-b",
        "copy_from": "sam",
    }
    request = Requests.activate_profile("alex")
    assert (request.method, request.path) == (
        "POST",
        "/profiles/alex/activate",
    )
    assert Requests.models("gesture", camera_uid="c").params == {
        "camera_uid": "c"
    }


def test_px_per_cm_follows_the_screen_size():
    def settings(size_mm):
        return SimpleNamespace(screen=SimpleNamespace(size_mm=size_mm))

    assert px_per_cm(settings([508, 286]), 1920) == pytest.approx(1920 / 50.8)
    # Unset: 96 pixels per inch, as calibration assumes
    assert px_per_cm(settings(None), 1920) == pytest.approx(96 / 2.54)


def test_px_per_cm_takes_the_clients_settings_model():
    # As eyetek.settings() returns it: size_mm is a root model, not a list
    screen = ScreenSettings.model_validate(
        {"size_mm": [508, 286], "source": "manual"}
    )
    settings = SimpleNamespace(screen=screen)
    assert px_per_cm(settings, 1920) == pytest.approx(1920 / 50.8)
