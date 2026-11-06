"""
Calibration session protocols, end to end: a real engine with a file-backed
camera, a WebSocket client playing the UI's part, and quick stand-ins for
training.
"""

import json
import os
import time

import pytest

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from eyetek import engine as engine_module
from eyetek.api.app import create_app
from eyetek.camera import file_camera
from eyetek.config import PipelineConfig


WS = "ws://localhost:8080"


def fake_finetune(progress, recordings, out_dir, dwell_time):
    # A model per camera, each from its own recording, as the real training
    paths = []
    for i, camera_uid in enumerate(recordings):
        progress(i + 1, len(recordings))
        path = os.path.join(out_dir, f"model_{1790000000 + i}_0123.pt")
        open(path, "wb").close()
        paths.append(path)
    return paths


def fake_train_gestures(progress, camera_uid, recordings, gesture_dir,
                        out_dir):  # fmt: skip
    from eyetek.gestures.data import find_gesture_recordings
    from eyetek.gestures.train import new_camera_model

    # As the real training: the newest recording of each gesture, plus the
    # given ones
    found = find_gesture_recordings(camera_uid, gesture_dir)
    used = {g.name: p for g, p in found.items()} | dict(recordings)
    progress(1, 1)
    path = os.path.join(out_dir, "gestures_test.pt")
    new_camera_model(camera_uid).save(
        path, cam_uid=camera_uid, time_ms=1, recordings=used
    )
    return path


@pytest.fixture
def setup(make_engine, video_camera, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "finetune_tracking", fake_finetune)
    monkeypatch.setattr(engine_module, "train_gestures", fake_train_gestures)
    engine = make_engine([video_camera])
    app = create_app(engine, webui_dir=str(tmp_path / "no-ui"))
    with TestClient(app, base_url="http://localhost:8080") as client:
        yield engine, client


def receive_until(ws, kind, limit=500):
    """Messages up to and including the first of the given type."""
    messages = []
    for _ in range(limit):
        msg = ws.receive_json()
        messages.append(msg)
        if msg["type"] == "error":
            raise AssertionError(msg["detail"])
        if msg["type"] == kind:
            return messages
    raise AssertionError(f"No {kind} message")


def target(i):
    return dict(type="target", timestamp=1000 + i, origin=[0, 0],
                coord=[100 + i, 200], vel=[0, 0])  # fmt: skip


def send_targets(ws, count):
    """
    Send targets over time, as a page does: the recorder may still be
    connecting to the event bus as the session becomes ready (it misses
    what's sent before), and a recording needs time for some video.
    """
    for i in range(count):
        ws.send_json(target(i))
        time.sleep(0.05)


def recordings(folder):
    return [n for n in os.listdir(folder) if n.startswith("record_")]


def test_tracking_calibration(setup, video_camera):
    engine, client = setup
    uid = video_camera.camera_uid
    engine.apply(PipelineConfig(tracking=dict(mode="head")))  # to restore
    # 2200 pixels across 508 mm (20 inches): 110 pixels per inch
    engine.settings.update(
        dict(screen=dict(size_mm=[508, 286], source="card"))
    )

    url = WS + "/api/v1/sessions/tracking-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(
            dict(
                type="start",
                settings=dict(dwell_preset="lenient", repeat=2),
                screen=dict(screen=dict(width=2200, height=1238)),
                extra=dict(profile="p1"),
            )
        )
        turn = ws.receive_json()
        assert turn["type"] == "camera"
        assert (turn["index"], turn["total"]) == (0, 1)
        assert turn["camera"]["camera_uid"] == uid
        assert ws.receive_json() == dict(type="state", state="acquiring")
        receive_until(ws, "state")  # ready
        status = engine.status()
        assert status.session.owner == "a tracking calibration"
        assert status.pipeline.models == {uid: "base"}
        assert status.pipeline.config.tracking.weights == (1, 1, 0)

        ws.send_json(dict(type="reset", target=0))
        send_targets(ws, 30)
        ws.send_json(dict(type="finish"))
        messages = receive_until(ws, "saved")

    training = [m for m in messages if m["type"] == "training"]
    assert training[0] == dict(type="training", step=0, total=None)
    assert dict(type="training", step=1, total=1) in training
    [calibration] = messages[-1]["calibrations"]
    assert calibration["id"] == "model_1790000000_0123.pt"
    assert calibration["camera_uid"] == uid

    # The new calibration is the camera's active one, described in the
    # registry, and the restored pipeline uses it
    assert engine.settings.get().tracking.calibrations == {
        uid: calibration["id"]
    }
    settings = calibration["meta"]["settings"]
    assert settings["dwell_preset"] == "lenient" and settings["repeat"] == 2
    assert "dwell_time" in settings
    status = engine.status()
    assert status.session is None
    assert status.pipeline.config.tracking.mode == "head"
    assert status.pipeline.models == {uid: calibration["id"]}

    # The recording is kept, with the targets and the screen density
    calib_dir = engine.registry.model_dir("tracking")
    [record] = recordings(calib_dir)
    with open(os.path.join(calib_dir, record, "record.json")) as f:
        extra = json.load(f)["extra"]
    assert extra["screen"]["physicalDotsPerInch"] == 110
    assert extra["screen"]["physicalDotsPerInchSource"] == "card"
    assert extra["client"] == dict(profile="p1")
    assert extra["camera"]["camera_uid"] == uid
    assert os.path.isfile(os.path.join(calib_dir, record, "targets.npz"))


@pytest.fixture
def two_camera_setup(make_engine, video_camera, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "finetune_tracking", fake_finetune)
    second = file_camera(video_camera.path, name="Test video 2")
    engine = make_engine([video_camera, second])
    app = create_app(engine, webui_dir=str(tmp_path / "no-ui"))
    with TestClient(app, base_url="http://localhost:8080") as client:
        yield engine, client, [video_camera, second]


def calibrate_turn(ws, engine, uid):
    """One camera's turn: its targets, then finish."""
    turn = receive_until(ws, "camera")[-1]
    assert turn["camera"]["camera_uid"] == uid
    receive_until(ws, "state")  # acquiring
    receive_until(ws, "state")  # ready
    # The camera is alone in the pipeline, and being recorded
    assert engine.status().pipeline.tracking_cameras == [uid]
    assert engine.status().recording.ready
    ws.send_json(dict(type="reset", target=0))
    send_targets(ws, 10)
    ws.send_json(dict(type="finish"))
    return turn


def test_several_cameras_are_calibrated_in_turn(two_camera_setup):
    engine, client, cameras = two_camera_setup
    uids = [c.camera_uid for c in cameras]
    engine.settings.update(dict(tracking=dict(cameras=uids)))

    url = WS + "/api/v1/sessions/tracking-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(dict(type="start"))  # the tracking cameras
        turns = [calibrate_turn(ws, engine, uid) for uid in uids]
        messages = receive_until(ws, "saved")
    assert [(t["index"], t["total"]) for t in turns] == [(0, 2), (1, 2)]

    # A calibration per camera, each from its own recording, each now its
    # camera's active one
    calibrations = messages[-1]["calibrations"]
    assert [c["camera_uid"] for c in calibrations] == uids
    assert len({c["id"] for c in calibrations}) == 2
    assert dict(type="training", step=2, total=2) in messages
    calib_dir = engine.registry.model_dir("tracking")
    records = sorted(recordings(calib_dir))
    assert len(records) == 2
    for record, uid in zip(records, uids):
        with open(os.path.join(calib_dir, record, "record.json")) as f:
            meta = json.load(f)
        assert [c["camera_uid"] for c in meta["cameras"]] == [uid]
        assert meta["extra"]["camera"]["camera_uid"] == uid
    assert [c["meta"]["recording"] for c in calibrations] == records
    expected = {uid: c["id"] for uid, c in zip(uids, calibrations)}
    assert engine.settings.get().tracking.calibrations == expected
    status = engine.start_pipeline()
    assert status.pipeline.models == expected
    assert status.session is None

    # Or only the cameras asked for
    with client.websocket_connect(url) as ws:
        ws.send_json(dict(type="start", cameras=["Test video 2"]))
        calibrate_turn(ws, engine, uids[1])
        calibrations = receive_until(ws, "saved")[-1]["calibrations"]
    assert [c["camera_uid"] for c in calibrations] == uids[1:]


def test_cancelling_a_later_turn_discards_every_recording(two_camera_setup):
    engine, client, cameras = two_camera_setup
    uids = [c.camera_uid for c in cameras]
    url = WS + "/api/v1/sessions/tracking-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(dict(type="start", cameras=uids))
        calibrate_turn(ws, engine, uids[0])
        receive_until(ws, "camera")  # the second camera's turn
        receive_until(ws, "state")  # acquiring
        ws.send_json(dict(type="cancel"))
    # Even though the client left in the middle of the switch to the
    # second camera
    deadline = time.monotonic() + 30
    while engine.status().session is not None:
        assert time.monotonic() < deadline
        time.sleep(0.1)
    assert recordings(engine.registry.model_dir("tracking")) == []
    assert engine.settings.get().tracking.calibrations == {}


def test_calibration_can_leave_the_active_model_alone(setup, video_camera):
    engine, client = setup
    url = WS + "/api/v1/sessions/tracking-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(dict(type="start", activate=False, label="Desk"))
        receive_until(ws, "state")  # acquiring
        receive_until(ws, "state")  # ready
        ws.send_json(dict(type="reset", target=0))
        send_targets(ws, 10)
        ws.send_json(dict(type="finish"))
        [calibration] = receive_until(ws, "saved")[-1]["calibrations"]
    assert calibration["label"] == "Desk"
    assert engine.settings.get().tracking.calibrations == {}


def test_target_recording(setup, video_camera):
    engine, client = setup
    uid = video_camera.camera_uid
    engine.apply(PipelineConfig(tracking=dict(mode="head")))  # to restore
    engine.settings.update(
        dict(screen=dict(size_mm=[508, 286], source="card"))
    )

    url = WS + "/api/v1/sessions/target-recording"
    with client.websocket_connect(url) as ws:
        ws.send_json(
            dict(
                type="start",
                settings=dict(rows=2, cols=3, repeat=2, dwell=1.5),
                screen=dict(screen=dict(width=2200, height=1238)),
                extra=dict(profile="p1"),
            )
        )
        assert ws.receive_json() == dict(type="state", state="acquiring")
        receive_until(ws, "state")  # ready
        status = engine.status()
        assert status.session.owner == "a target recording"
        assert status.pipeline.models == {uid: "base"}
        assert [c.camera_uid for c in status.pipeline.cameras] == [uid]
        assert status.recording.kind == "record"

        send_targets(ws, 30)
        ws.send_json(dict(type="finish"))
        saved = receive_until(ws, "saved")[-1]["recording"]

    assert saved["kind"] == "record"
    assert saved["extra"]["purpose"] == "targets"
    settings = saved["extra"]["settings"]
    assert settings == dict(
        rows=2,
        cols=3,
        repeat=2,
        dwell=1.5,
        transit=0.7,
        countdown=3.0,
        randomize=True,
        fullscreen=True,
    )
    assert [c["camera_uid"] for c in saved["extra"]["cameras"]] == [uid]

    # The pipeline is restored, nothing was trained, and the recording is
    # kept in the recordings folder, with the targets and the screen density
    status = engine.status()
    assert status.session is None
    assert status.pipeline.config.tracking.mode == "head"
    assert engine.settings.get().tracking.calibrations == {}
    folder = os.path.dirname(saved["path"])
    assert os.path.basename(folder) == "record"
    assert recordings(folder) == [saved["id"]]
    with open(os.path.join(saved["path"], "record.json")) as f:
        meta = json.load(f)
    assert meta["extra"]["screen"]["physicalDotsPerInch"] == 110
    assert meta["extra"]["screen"]["physicalDotsPerInchSource"] == "card"
    assert meta["extra"]["client"] == dict(profile="p1")
    assert meta["system"]["cameras"][uid] == dict(fov=None, built_in=None)
    assert os.path.isfile(os.path.join(saved["path"], "targets.npz"))

    # It's what the base model trains on by default (once it has faces,
    # which the test video lacks)
    from eyetek.model.run_data import load_runs
    from eyetek.model.train import recorded_for_targets

    [run] = load_runs(folder)
    assert run.camera_uid == uid
    assert run.density_source == "card"
    assert recorded_for_targets(run)


@pytest.mark.parametrize(
    "start, error",
    [
        (dict(settings=dict(rows=0)), '"rows" must be between 1 and 10'),
        (dict(settings=dict(dwell="x")), '"dwell" must be a number'),
        (dict(cameras=["nope"]), "Camera not connected: nope"),
        (dict(cameras=[]), '"cameras" must be a list of cameras'),
    ],
)
def test_invalid_recording_start(setup, start, error):
    engine, client = setup
    url = WS + "/api/v1/sessions/target-recording"
    with client.websocket_connect(url) as ws:
        ws.send_json(dict(type="start", **start))
        assert ws.receive_json() == dict(type="error", detail=error)
    assert engine.status().session is None


def test_gesture_calibration(setup, video_camera):
    engine, client = setup
    uid = video_camera.camera_uid
    url = WS + "/api/v1/sessions/gesture-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(
            dict(
                type="start",
                gesture="SMILE",
                settings=dict(mode="up", repeat=3, pause_dur=1, gest_dur=1),
            )
        )
        receive_until(ws, "state")  # acquiring
        receive_until(ws, "state")  # ready
        send_targets(ws, 10)
        ws.send_json(dict(type="finish"))
        messages = receive_until(ws, "saved")

    model = messages[-1]["model"]
    assert model["gestures"] == ["SMILE"]
    assert engine.settings.get().gestures.models == {uid: model["id"]}
    status = engine.status()
    assert status.session is None and status.pipeline.state == "stopped"

    # Training reads the sweep from the recording's settings
    gesture_dir = engine.registry.model_dir("gesture")
    [record] = recordings(gesture_dir)
    with open(os.path.join(gesture_dir, record, "record.json")) as f:
        settings = json.load(f)["extra"]["settings"]
    assert settings["gesture_type"] == "SMILE" and settings["mode"] == "up"
    assert settings["gest_dur"] == 1 and settings["pause_dur"] == 1


def record_gesture(client, gesture, **finish):
    """Run a gesture calibration; returns the messages after finishing."""
    url = WS + "/api/v1/sessions/gesture-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(
            dict(
                type="start",
                gesture=gesture,
                settings=dict(repeat=3, pause_dur=1, gest_dur=1),
            )
        )
        receive_until(ws, "state")  # acquiring
        receive_until(ws, "state")  # ready
        send_targets(ws, 10)
        ws.send_json(dict(type="finish", **finish))
        return receive_until(ws, "recorded" if finish else "saved")


def test_gesture_recordings_can_be_trained_later(setup, video_camera):
    engine, client = setup
    uid = video_camera.camera_uid
    url = f"/api/v1/gestures/{uid}"
    assert client.get(url).json() == dict(
        camera_uid=uid, model=None, recordings=[]
    )

    # Recording without training keeps the recording, and trains nothing
    for gesture in ("SMILE", "BROWS_UP"):
        messages = record_gesture(client, gesture, train=False)
        recording = messages[-1]["recording"]
        assert recording["gesture"] == gesture
        assert recording["trained"] is False
        assert not any(m["type"] == "training" for m in messages)
    assert engine.jobs.list() == []
    data = client.get(url).json()
    assert data["model"] is None
    assert [r["gesture"] for r in data["recordings"]] == [
        "BROWS_UP",
        "SMILE",
    ]

    # One training covers both
    job = client.post(f"{url}/train").json()
    job = engine.jobs.wait(job["id"], timeout=60)
    assert job.state == "succeeded", job.error
    assert job.result["gestures"] == ["BROWS_UP", "SMILE"]
    data = client.get(url).json()
    assert data["model"]["id"] == job.result["id"]
    assert all(r["trained"] for r in data["recordings"])
    assert engine.settings.get().gestures.models == {uid: job.result["id"]}


def test_later_training_options(setup, video_camera):
    engine, client = setup
    uid = video_camera.camera_uid
    record_gesture(client, "SMILE", train=False)
    r = client.post(
        f"/api/v1/gestures/{uid}/train",
        json=dict(activate=False, label="Evening"),
    )
    job = engine.jobs.wait(r.json()["id"], timeout=60)
    assert job.state == "succeeded", job.error
    assert job.result["label"] == "Evening"
    assert engine.settings.get().gestures.models == {}


def test_training_without_recordings_is_refused(setup):
    engine, client = setup
    r = client.post("/api/v1/gestures/nope/train")
    assert r.status_code == 400 and "No gesture recordings" in r.text


def test_cancel_discards_everything(setup):
    engine, client = setup
    url = WS + "/api/v1/sessions/tracking-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(dict(type="start"))
        receive_until(ws, "state")  # acquiring
        receive_until(ws, "state")  # ready
        ws.send_json(dict(type="cancel"))
        # The server closes the session (after any pending messages)
        with pytest.raises(WebSocketDisconnect):
            for _ in range(100):
                assert ws.receive_json()["type"] == "tracking"
    status = engine.status()
    assert status.session is None and status.recording is None
    assert status.pipeline.state == "stopped"
    assert recordings(engine.registry.model_dir("tracking")) == []


@pytest.mark.parametrize(
    "start, error",
    [
        (dict(type="nope"), "start"),
        (dict(type="start", settings=dict(dwell_preset="x")), "dwell_preset"),
        (dict(type="start", settings=dict(repeat=99)), "repeat"),
        (dict(type="start", camera="Nope"), "not connected"),
        (dict(type="start", cameras=["Nope"]), "not connected"),
        (dict(type="start", cameras="Nope"), '"cameras"'),
        (dict(type="start", activate="no"), '"activate"'),
        (dict(type="start", label=3), '"label"'),
    ],
)
def test_invalid_tracking_start(setup, start, error):
    engine, client = setup
    url = WS + "/api/v1/sessions/tracking-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(start)
        msg = ws.receive_json()
    assert msg["type"] == "error" and error in msg["detail"]
    assert engine.status().session is None


@pytest.mark.parametrize(
    "start, error",
    [
        (dict(gesture="WAVE"), "Unknown gesture"),
        (dict(gesture="BLINK_EITHER"), "calibrate BLINK_LEFT or BLINK_RIGHT"),
        (dict(gesture="SMILE", settings=dict(mode="left")), '"up"'),
        (dict(gesture="SMILE", settings=dict(repeat=3)), "pause_dur"),
    ],
)
def test_invalid_gesture_start(setup, start, error):
    engine, client = setup
    url = WS + "/api/v1/sessions/gesture-calibration"
    with client.websocket_connect(url) as ws:
        ws.send_json(dict(type="start", **start))
        msg = ws.receive_json()
    assert msg["type"] == "error" and error in msg["detail"]


def test_busy_engine_is_reported(setup):
    engine, client = setup
    claim = engine.claim("something else")
    try:
        url = WS + "/api/v1/sessions/tracking-calibration"
        with client.websocket_connect(url) as ws:
            ws.send_json(dict(type="start"))
            error = ws.receive_json()  # before any camera's turn
        assert error["type"] == "error" and "busy" in error["detail"]
    finally:
        engine.release(claim)
