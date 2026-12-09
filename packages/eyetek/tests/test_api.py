import asyncio
import json
import threading

import pytest

from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException
from starlette.websockets import WebSocketDisconnect

from eyetek.api.app import WebUIFiles, create_app
from eyetek.api.ws import DEFAULT_EVENT_TYPES
from eyetek.api.security import SecurityConfig
from eyetek.camera import CameraInfo
from eyetek.common import ZmqManager, mp_context
from eyetek.config import PipelineConfig
from eyetek.engine import (
    EngineBusy,
    EngineError,
    EngineStatus,
    PipelineStatus,
    RecordingInfo,
)
from eyetek.event_proxy import EventProxy, send_event, subscribe_events
from eyetek.events import bus_to_event
from eyetek.messages import (
    DiscreteGesture,
    EngineEvent,
    FilteredPosition,
    StreamSample,
)
from eyetek.pipeline import PipelineError
from eyetek.registry import ModelRegistry
from eyetek.settings import (
    SETTINGS_VERSION,
    SettingsStore,
    apply_overrides,
)


# The test client ignores base_url for WebSockets
WS = "ws://localhost:8080"

CAMERA = CameraInfo(
    0, "Cam", 200, "V4L2", "/dev/video0", 1, 2, "test", "0123456789abcdef"
)


class FakeJobs:
    def list(self):
        return []

    def get(self, job_id):
        raise KeyError(job_id)

    def cancel(self, job_id):
        raise KeyError(job_id)

    def running(self):
        return []


class FakeEngine:
    """Records calls; behaves like an idle engine."""

    public = False

    def __init__(self, tmp_path):
        self.calls = []
        self.settings = SettingsStore(str(tmp_path / "settings.json"))
        self.registry = ModelRegistry(
            str(tmp_path / "calib"), str(tmp_path / "gesture")
        )
        self.jobs = FakeJobs()
        self.busy = False

    def status(self):
        return EngineStatus(
            version="test",
            time_ms=1,
            public=False,
            pipeline=PipelineStatus(),
            profile=self.settings.active_profile(),
        )

    def create_profile(self, name, profile_id=None, copy_from=None):
        return self.settings.create_profile(name, profile_id, copy_from)

    def rename_profile(self, profile_id, name):
        return self.settings.rename_profile(profile_id, name)

    def delete_profile(self, profile_id):
        self.settings.delete_profile(profile_id)

    def activate_profile(self, profile_id):
        self.settings.activate(profile_id)
        return self.status()

    def list_cameras(self):
        return [CAMERA]

    def apply(self, config):
        assert isinstance(config, PipelineConfig)
        if "missing" in config.tracking.cameras:
            raise PipelineError("Camera not connected: missing")
        if self.busy:
            raise EngineBusy("Eyetek is busy with a calibration")
        self.calls.append(("apply", config))
        return self.status()

    def start_pipeline(self, **options):
        apply_overrides(self.settings.get(), options.get("overrides"))
        self.calls.append(("start", options))
        return self.status()

    def stop_pipeline(self):
        self.calls.append(("stop",))
        return self.status()

    def start_recording(self, kind="record", extra=None, plugins=None):
        if ("record", "record", None) in self.calls:
            raise EngineError("Already recording")
        self.calls.append(("record", kind, extra))
        return RecordingInfo(id="r", kind=kind, path="/r", started_ms=1)

    def stop_recording(self):
        return None


@pytest.fixture
def engine(tmp_path):
    return FakeEngine(tmp_path)


@pytest.fixture
def client(engine, tmp_path):
    app = create_app(engine, webui_dir=str(tmp_path / "no-ui"))
    with TestClient(app, base_url="http://localhost:8080") as client:
        yield client


# --- REST ------------------------------------------------------------------


def test_health_and_info(client):
    assert client.get("/api/v1/health").json() == {"ok": True}
    info = client.get("/api/v1/info").json()
    assert info["api_version"] == "1" and info["public"] is False
    assert info["device"] in ("cpu", "cuda", "mps")


def test_status_and_cameras(client):
    assert client.get("/api/v1/status").json()["pipeline"]["state"] == (
        "stopped"
    )
    [camera] = client.get("/api/v1/cameras").json()
    assert camera["camera_uid"] == CAMERA.camera_uid


def test_meta(client):
    meta = client.get("/api/v1/meta").json()
    gestures = {g["name"]: g for g in meta["gestures"]}
    assert gestures["SMILE"]["direction"] == "up"
    assert gestures["BLINK_EITHER"]["trainable"] is False
    assert gestures["BLINK_EITHER"]["components"] == [
        "BLINK_LEFT",
        "BLINK_RIGHT",
    ]
    modes = {m["id"]: m for m in meta["track_modes"]}
    assert list(modes) == ["head_eyes", "head", "eyes", "body"]
    assert modes["body"]["weights"] is None and modes["body"]["joystick"]
    assert modes["head"]["weights"] == [0, 0, 1]
    presets = {p["id"]: p for p in meta["dwell_presets"]}
    assert presets["default"]["default"] is True
    assert "dwell_time" in presets["very_strict"]["settings"]
    assert gestures["SMILE"]["instruction"] == "Smile broadly"
    assert gestures["BLINK_EITHER"]["instruction"] is None

    # Calibration settings: the defaults are within the limits, and the
    # tracking default's preset exists
    for kind in ("tracking_calibration", "gesture_calibration"):
        options = meta[kind]
        for key, limit in options["limits"].items():
            assert limit["min"] <= options["defaults"][key] <= limit["max"]
    default_preset = meta["tracking_calibration"]["defaults"]["dwell_preset"]
    assert presets[default_preset]["default"] is True
    assert meta["gesture_calibration"]["defaults"]["repeat"] == 8

    # The mouse's actions are the bindings' fields, with the defaults
    actions = {a["id"]: a for a in meta["mouse"]["actions"]}
    defaults = meta["mouse"]["defaults"]
    assert list(actions) == list(defaults["bindings"])
    assert actions["left_click"]["kind"] == "hold"
    assert actions["double_click"]["kind"] == "click"
    assert actions["pause"]["kind"] == "special"
    assert all(a["label"] and a["description"] for a in actions.values())
    assert defaults == client.get("/api/v1/settings").json()["mouse"]


def test_pipeline(client, engine):
    r = client.put("/api/v1/pipeline", json=dict(tracking=dict(mode="eyes")))
    assert r.status_code == 200
    assert engine.calls[-1][1].tracking.mode == "eyes"
    assert client.post("/api/v1/pipeline/start").status_code == 200
    assert client.post("/api/v1/pipeline/stop").status_code == 200
    assert [c[0] for c in engine.calls] == ["apply", "start", "stop"]


def test_pipeline_start_options(client, engine):
    start = "/api/v1/pipeline/start"
    overrides = dict(tracking=dict(mode="head"))
    r = client.post(start, json=dict(overrides=overrides, client="Test app"))
    assert r.status_code == 200
    assert engine.calls[-1] == (
        "start",
        dict(overrides=overrides, client="Test app"),
    )
    # Left out: kept; null: cleared
    client.post(start, json=dict(client="Other"))
    assert engine.calls[-1] == ("start", dict(client="Other"))
    client.post(start, json=dict(overrides=None))
    assert engine.calls[-1] == ("start", dict(overrides=None))
    client.post(start)
    assert engine.calls[-1] == ("start", {})

    r = client.post(start, json=dict(overrides=dict(tracking=dict(mode="x"))))
    assert r.status_code == 422
    r = client.post(start, json=dict(overides={}))
    assert r.status_code == 422  # typos are rejected


def test_pipeline_errors(client, engine):
    r = client.put("/api/v1/pipeline", json=dict(tracking=dict(mode="x")))
    assert r.status_code == 422
    r = client.put("/api/v1/pipeline", json=dict(cmaera="0"))
    assert r.status_code == 422  # typos are rejected
    config = dict(tracking=dict(cameras=["missing"]))
    r = client.put("/api/v1/pipeline", json=config)
    assert r.status_code == 400 and "missing" in r.json()["detail"]
    engine.busy = True
    r = client.put("/api/v1/pipeline", json={})
    assert r.status_code == 409 and "busy" in r.json()["detail"]


def test_recording(client, engine):
    r = client.post("/api/v1/recording", json=dict(extra=dict(a=1)))
    assert r.status_code == 200 and r.json()["id"] == "r"
    assert engine.calls[-1] == ("record", "record", dict(a=1))
    assert client.post("/api/v1/recording").status_code == 200
    assert client.post("/api/v1/recording").status_code == 409


def test_models(client, engine):
    import os

    path = os.path.join(
        engine.registry.model_dir("tracking"), "model_1_0100.pt"
    )
    open(path, "wb").close()
    models = client.get("/api/v1/models/tracking").json()
    assert [m["id"] for m in models] == ["model_1_0100.pt"]
    r = client.patch(
        "/api/v1/models/tracking/model_1_0100.pt", json=dict(label="Desk")
    )
    assert r.json()["label"] == "Desk"
    assert client.get("/api/v1/models/tracking/nope.pt").status_code == 404
    assert client.get("/api/v1/models/other").status_code == 422
    active = client.get(f"/api/v1/models/tracking/active/{CAMERA.camera_uid}")
    assert active.json()["id"] == "model_1_0100.pt"
    # A profile's choice, without activating it
    path = os.path.join(
        engine.registry.model_dir("tracking"), "model_2_0100.pt"
    )
    open(path, "wb").close()
    engine.settings.create_profile("Alex")
    engine.settings.set_active_calibration(
        CAMERA.camera_uid, "model_1_0100.pt", "alex"
    )
    url = f"/api/v1/models/tracking/active/{CAMERA.camera_uid}"
    assert client.get(url).json()["id"] == "model_2_0100.pt"  # newest
    r = client.get(url, params=dict(profile="alex"))
    assert r.json()["id"] == "model_1_0100.pt"
    assert client.get(url, params=dict(profile="nobody")).status_code == 404
    os.remove(path)
    r = client.delete("/api/v1/models/tracking/model_1_0100.pt")
    assert r.status_code == 204
    assert client.get("/api/v1/models/tracking").json() == []


def test_jobs(client):
    assert client.get("/api/v1/jobs").json() == []
    assert client.get("/api/v1/jobs/x").status_code == 404
    assert client.delete("/api/v1/jobs/x").status_code == 404


def test_settings(client):
    r = client.patch("/api/v1/settings", json=dict(tracking=dict(mode="head")))
    assert r.status_code == 200 and r.json()["tracking"]["mode"] == "head"
    assert client.get("/api/v1/settings").json()["tracking"]["mode"] == "head"
    r = client.patch("/api/v1/settings", json=dict(tracking=dict(mode="x")))
    assert r.status_code == 422
    r = client.patch("/api/v1/settings", json=dict(nope=1))
    assert r.status_code == 422

    patch = dict(mouse=dict(bindings=dict(pause=None), follow="click"))
    r = client.patch("/api/v1/settings", json=patch)
    assert r.status_code == 200
    mouse = client.get("/api/v1/settings").json()["mouse"]
    assert mouse["bindings"]["pause"] is None and mouse["follow"] == "click"
    patch = dict(mouse=dict(bindings=dict(pause="SMILE")))  # SMILE is taken
    r = client.patch("/api/v1/settings", json=patch)
    assert r.status_code == 422


def test_settings_from_a_newer_eyetek_are_not_saved_over(client, engine):
    # Written by a newer Eyetek after this one loaded the settings
    path = engine.settings.path
    with open(path, "w") as f:
        json.dump(dict(version=SETTINGS_VERSION + 1), f)
    with open(path) as f:
        text = f.read()
    r = client.patch("/api/v1/settings", json=dict(autostart=True))
    assert r.status_code == 409
    assert "is from a newer Eyetek" in r.json()["detail"]
    with open(path) as f:
        assert f.read() == text


def test_profiles(client):
    url = "/api/v1/profiles"
    assert client.get(url).json() == [
        dict(id="default", name="Default", active=True)
    ]
    r = client.post(url, json=dict(name="Alex"))
    assert r.status_code == 200
    assert r.json() == dict(id="alex", name="Alex", active=False)
    r = client.post(url, json=dict(name="alex"))
    assert r.status_code == 400 and "already" in r.json()["detail"]
    r = client.post(url, json=dict(name="Sam", id="Not valid"))
    assert r.status_code == 400
    r = client.post(url, json=dict(name="Sam", copy_from="nobody"))
    assert r.status_code == 404
    assert client.post(url, json=dict(nmae="Sam")).status_code == 422

    r = client.patch(f"{url}/alex", json=dict(name="Alex B."))
    assert r.json()["name"] == "Alex B."
    assert client.get(f"{url}/alex").json()["name"] == "Alex B."
    assert client.get(f"{url}/nobody").status_code == 404
    r = client.patch(f"{url}/default", json=dict(name="Mine"))
    assert r.status_code == 400

    # Settings changes go to the active profile
    r = client.post(f"{url}/alex/activate")
    assert r.status_code == 200 and r.json()["profile"]["id"] == "alex"
    assert client.get("/api/v1/status").json()["profile"]["id"] == "alex"
    client.patch("/api/v1/settings", json=dict(tracking=dict(mode="eyes")))
    client.post(f"{url}/default/activate")
    assert client.get("/api/v1/settings").json()["tracking"]["mode"] == (
        "head_eyes"
    )
    assert client.post(f"{url}/nobody/activate").status_code == 404

    # A profile's settings, whether or not it's active
    r = client.patch(
        f"{url}/alex/settings",
        json=dict(tracking=dict(calibrations=dict(cam1="model_1_0100.pt"))),
    )
    assert r.json()["tracking"]["mode"] == "eyes"  # Alex's, from above
    assert r.json()["tracking"]["calibrations"] == {"cam1": "model_1_0100.pt"}
    assert (
        client.get("/api/v1/settings").json()["tracking"]["calibrations"] == {}
    )
    assert (
        client.get(f"{url}/alex/settings").json()["tracking"]["mode"] == "eyes"
    )
    r = client.patch(
        f"{url}/alex/settings", json=dict(tracking=dict(mode="x"))
    )
    assert r.status_code == 422
    assert client.get(f"{url}/nobody/settings").status_code == 404

    assert client.delete(f"{url}/alex").status_code == 204
    assert client.delete(f"{url}/alex").status_code == 404
    assert client.delete(f"{url}/default").status_code == 400
    assert [p["id"] for p in client.get(url).json()] == ["default"]


def test_openapi_includes_event_schemas(client):
    schema = client.get("/openapi.json").json()
    for name in (
        "PositionEvent",
        "GestureEvent",
        "TargetEventModel",
        "SettingsEvent",
        "MouseSettings",
    ):
        assert name in schema["components"]["schemas"]
    ops = {
        op["operationId"]
        for path in schema["paths"].values()
        for op in path.values()
    }
    assert {"get_status", "apply_pipeline", "list_models"} <= ops


def test_engine_less_app_answers_503(tmp_path):
    app = create_app(None, webui_dir=str(tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/api/v1/status").status_code == 503
        assert client.get("/api/v1/health").status_code == 200


def test_webui_is_served(engine, tmp_path):
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<p>ui</p>")
    app = create_app(engine, webui_dir=str(tmp_path / "ui"))
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/").text == "<p>ui</p>"
        assert client.get("/api/v1/health").status_code == 200


def test_placeholder_without_webui(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Eyetek is running" in r.text


# --- Security --------------------------------------------------------------


def test_dns_rebinding_is_refused(engine, tmp_path):
    app = create_app(engine, webui_dir=str(tmp_path))
    with TestClient(app, base_url="http://evil.example:8080") as client:
        assert client.get("/api/v1/status").status_code == 403
    for host in ("http://127.0.0.1:8080", "http://[::1]:8080"):
        with TestClient(app, base_url=host) as client:
            assert client.get("/api/v1/status").status_code == 200


def test_cross_origin_requests_are_refused(client):
    evil = {"Origin": "https://evil.example"}
    assert client.post("/api/v1/pipeline/stop", headers=evil).status_code == (
        403
    )
    same = {"Origin": "http://localhost:8080"}
    assert client.post("/api/v1/pipeline/stop", headers=same).status_code == (
        200
    )
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(WS + "/api/v1/events", headers=evil):
            pass


def test_dev_mode_allows_the_ui_dev_server(engine, tmp_path):
    app = create_app(engine, dev=True, webui_dir=str(tmp_path))
    with TestClient(app, base_url="http://localhost:8080") as client:
        dev = {"Origin": "http://localhost:5173"}
        r = client.get("/api/v1/status", headers=dev)
        assert r.status_code == 200
        assert r.headers["access-control-allow-origin"] == (
            "http://localhost:5173"
        )


def test_token(engine, tmp_path):
    security = SecurityConfig(token="s3cret", check_host=False)
    app = create_app(engine, security=security, webui_dir=str(tmp_path))
    with TestClient(app, base_url="http://192.168.1.5:8080") as client:
        assert client.get("/api/v1/health").status_code == 200  # exempt
        assert client.get("/api/v1/status").status_code == 401
        bad = {"Authorization": "Bearer nope"}
        assert client.get("/api/v1/status", headers=bad).status_code == 401
        good = {"Authorization": "Bearer s3cret"}
        assert client.get("/api/v1/status", headers=good).status_code == 200

        # ?token= sets a cookie for the browser's later requests
        r = client.get("/api/v1/status?token=s3cret")
        assert r.status_code == 200
        assert "eyetek_token=s3cret" in r.headers["set-cookie"]
        assert client.get("/api/v1/status").status_code == 200


# --- WebSockets ------------------------------------------------------------


@pytest.fixture
def bus(bus_ports):
    """
    A running event bus on a private port block. Connections to it are
    made once it binds, so tests needn't wait for it; they keep sending
    until received.
    """
    stop = mp_context.Event()

    def run():
        EventProxy(stop_event=stop)()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(5)


def test_events_websocket(client, bus):
    position = FilteredPosition(7, *[(1.0, 2.0)] * 8)
    gesture = DiscreteGesture(8, 18, 1)
    done = threading.Event()

    def publish():
        # Keep publishing until received: messages sent before the
        # WebSocket's subscription reaches the bus are dropped (ZMQ's "slow
        # joiner"), so a single burst could leave the test waiting forever
        with ZmqManager() as zmq_mgr:
            sink = zmq_mgr.connect("PUB", f"tcp://127.0.0.1:{_sink_port()}")
            while not done.wait(0.05):
                send_event(sink, position)
                send_event(sink, gesture)

    publisher = threading.Thread(target=publish, daemon=True)
    publisher.start()
    try:
        with client.websocket_connect(WS + "/api/v1/events") as ws:
            assert ws.receive_json()["type"] == "status"  # sent first
            received = []
            while len(received) < 2:
                event = ws.receive_json()
                if event["type"] not in {e["type"] for e in received}:
                    received.append(event)
    finally:
        done.set()
        publisher.join(5)
    by_type = {e["type"]: e for e in received}
    assert by_type["position"]["mixed_pos"] == [1.0, 2.0]
    assert by_type["gesture"]["gesture"] == "SMILE"


def test_events_websocket_rejects_unknown_types(client, bus):
    with client.websocket_connect(WS + "/api/v1/events?types=nope") as ws:
        assert ws.receive_json()["type"] == "error"


def test_settings_come_first_when_asked_for(client):
    # Not among the default types, which old clients rely on
    assert "settings" not in DEFAULT_EVENT_TYPES
    current = client.get("/api/v1/settings").json()
    with client.websocket_connect(WS + "/api/v1/events?types=settings") as ws:
        assert ws.receive_json() == dict(type="settings", settings=current)


def test_settings_events_websocket(client, bus):
    published = dict(type="settings", settings=dict(tag="published"))
    done = threading.Event()

    def publish():
        # Until received (see test_events_websocket)
        with ZmqManager() as zmq_mgr:
            sink = zmq_mgr.connect("PUB", f"tcp://127.0.0.1:{_sink_port()}")
            while not done.wait(0.05):
                send_event(sink, EngineEvent(published))

    publisher = threading.Thread(target=publish, daemon=True)
    publisher.start()
    try:
        url = WS + "/api/v1/events?types=status,settings"
        with client.websocket_connect(url) as ws:
            # The current status and settings come first
            assert ws.receive_json()["type"] == "status"
            current = client.get("/api/v1/settings").json()
            assert ws.receive_json() == dict(type="settings", settings=current)
            while True:
                event = ws.receive_json()
                assert event["type"] == "settings"
                if event == published:
                    break
        with client.websocket_connect(
            WS + "/api/v1/events?types=settings"
        ) as ws:
            assert ws.receive_json() == dict(type="settings", settings=current)
    finally:
        done.set()
        publisher.join(5)


def test_ingest_websocket(client, bus):
    with ZmqManager() as zmq_mgr:
        socket = subscribe_events(zmq_mgr, target=True, stream_sample=True)
        with client.websocket_connect(WS + "/api/v1/ingest") as ws:
            ws.send_json(dict(type="nope"))
            assert ws.receive_json()["type"] == "error"
            ws.send_json(dict(type="stream", name="bad name", values=[1]))
            assert ws.receive_json()["type"] == "error"
            # Keep sending until both are received: messages sent before
            # the subscription reaches the ingest socket are dropped (ZMQ's
            # "slow joiner"), so a single send could be lost
            messages = [
                dict(type="target", timestamp=5, origin=[0, 0], coord=[1, 2]),
                dict(type="stream", name="imu", values=[1, 2, 3]),
            ]
            by_type = {}
            for _ in range(300):  # 30 s at most, should the bus be broken
                for message in messages:
                    ws.send_json(message)
                if socket.poll(100):
                    for parts in zmq_mgr.recv_all(socket):
                        event = bus_to_event(*parts)
                        by_type.setdefault(event["type"], event)
                if len(by_type) == 2:
                    break
    assert by_type.keys() == {"target", "stream"}
    target, stream = by_type["target"], by_type["stream"]
    assert target["type"] == "target" and target["coord"] == (1.0, 2.0)
    assert stream["type"] == "stream" and stream["values"] == [1, 2, 3]
    assert stream["timestamp"] > 0  # defaulted on receipt
    assert StreamSample("imu", 1, [1.0]).name == "imu"


def _sink_port():
    from eyetek.addresses import get_port

    return get_port("event_sink")


def test_single_page_app_routes_load_the_app(engine, tmp_path):
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<p>app</p>")
    (tmp_path / "ui" / "logo.svg").write_text("<svg/>")
    app = create_app(engine, webui_dir=str(tmp_path / "ui"))
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/tracking/calibrate").text == "<p>app</p>"
        assert client.get("/logo.svg").text == "<svg/>"
        assert client.get("/missing.png").status_code == 404
        assert client.get("/api/v1/nope").status_code == 404


def test_web_app_pages_are_revalidated_and_assets_kept(engine, tmp_path):
    # A new build must show on the next reload, so the pages (which name
    # the current assets) are never used without checking with the server
    (tmp_path / "ui" / "assets").mkdir(parents=True)
    (tmp_path / "ui" / "index.html").write_text("<p>app</p>")
    (tmp_path / "ui" / "assets" / "index-abc123.js").write_text("app()")
    app = create_app(engine, webui_dir=str(tmp_path / "ui"))
    with TestClient(app, base_url="http://localhost") as client:
        for page in ("/", "/index.html", "/tracking/calibrate"):
            response = client.get(page)
            assert response.headers["cache-control"] == "no-cache", page
        response = client.get("/assets/index-abc123.js")
        assert "immutable" in response.headers["cache-control"]


def test_single_page_app_refuses_api_paths_with_windows_separators(tmp_path):
    # Starlette gives StaticFiles Windows paths with backslashes
    (tmp_path / "index.html").write_text("<p>app</p>")
    files = WebUIFiles(directory=tmp_path)
    scope = {"type": "http", "method": "GET", "headers": []}
    with pytest.raises(HTTPException) as e:
        asyncio.run(files.get_response("api\\v1\\nope", scope))
    assert e.value.status_code == 404
