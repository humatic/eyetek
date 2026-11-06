"""The live video stream, from a real engine with a file-backed camera."""

import json
import time

import pytest

from fastapi.testclient import TestClient

from eyetek.api.app import create_app
from eyetek.api.video import HEADER_LENGTH
from eyetek.config import PipelineConfig


WS = "ws://localhost:8080"


@pytest.fixture
def setup(make_engine, video_camera, tmp_path):
    engine = make_engine([video_camera])
    app = create_app(engine, webui_dir=str(tmp_path / "no-ui"))
    with TestClient(app, base_url="http://localhost:8080") as client:
        yield engine, client


def wait_until_running(engine, timeout=60):
    deadline = time.monotonic() + timeout
    while engine.status().pipeline.state != "running":
        assert time.monotonic() < deadline, engine.status().pipeline
        time.sleep(0.2)


def parse(message):
    (length,) = HEADER_LENGTH.unpack(message[: HEADER_LENGTH.size])
    header = json.loads(
        message[HEADER_LENGTH.size : HEADER_LENGTH.size + length]
    )
    return header, message[HEADER_LENGTH.size + length :]


def test_video_streams_frames_with_landmarks(setup, video_camera):
    engine, client = setup
    uid = video_camera.camera_uid
    engine.apply(PipelineConfig(tracking=dict(cameras=[uid])))
    wait_until_running(engine)

    url = f"{WS}/api/v1/video?camera={uid}&landmarks=face,pose&fps=30"
    deadline = time.monotonic() + 60
    with client.websocket_connect(url) as ws:
        header, jpeg = parse(ws.receive_bytes())
        assert header["camera"] == uid
        assert header["width"] > 0 and header["height"] > 0
        # The synthetic video shows no one, so no landmarks are found
        assert header["face"] is None and header["pose"] is None
        assert jpeg[:2] == b"\xff\xd8"  # a JPEG

        # Frames keep up with the camera (20 fps, 50 ms apart), each with
        # both kinds of landmarks, once the landmarker is up (it can take a
        # while to start, e.g. on a fresh CI runner). A kind that never
        # arrives would hold every frame back until 15 were waiting: one
        # frame every 750 ms, for good.
        timestamps = [header["timestamp"]]
        while True:
            timestamps.append(parse(ws.receive_bytes())[0]["timestamp"])
            recent = timestamps[-13:]
            gaps = sorted(b - a for a, b in zip(recent, recent[1:]))
            assert all(gap > 0 for gap in gaps)
            if len(gaps) == 12 and gaps[len(gaps) // 2] < 300:
                break
            assert time.monotonic() < deadline, gaps


def test_video_refuses_unknown_landmarks(setup, video_camera):
    _, client = setup
    url = f"{WS}/api/v1/video?camera={video_camera.camera_uid}&landmarks=hands"
    with client.websocket_connect(url) as ws:
        message = ws.receive_json()
    assert message["type"] == "error" and "hands" in message["detail"]


def test_recording_takes_plugins(setup):
    engine, client = setup
    r = client.post("/api/v1/recording", json=dict(plugins=["nope.Missing"]))
    assert r.status_code == 400 and "Invalid plugins" in r.text
    r = client.post(
        "/api/v1/recording", json=dict(plugins=["eyetek.plugin.BasePlugin"])
    )
    assert r.status_code == 200, r.text
    assert client.post("/api/v1/recording/stop").json()["id"] == r.json()["id"]
