"""The live video stream, from a real engine with a file-backed camera."""

import json
import time

import pytest

from fastapi.testclient import TestClient

from eyetek.api.app import create_app
from eyetek.api.video import HEADER_LENGTH
from eyetek.common import ZmqManager
from eyetek.config import PipelineConfig
from eyetek.event_proxy import subscribe_events
from eyetek.messages import LandmarkResultHeader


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
    with ZmqManager() as zmq_mgr:
        socket = subscribe_events(zmq_mgr, face_result=True, pose_result=True)
        engine.apply(PipelineConfig(tracking=dict(cameras=[uid])))
        wait_until_running(engine)
        # Both kinds of landmarks are found on a streaming camera. The stream
        # waits for every kind it asks for, so a kind that never came would
        # hold each frame back until 15 were waiting: about one a second.
        kinds = set()
        deadline = time.monotonic() + 60
        while kinds != {"face", "pose"}:
            assert time.monotonic() < deadline, kinds
            if socket.poll(200):
                _, payload = socket.recv_multipart()[:2]
                header = LandmarkResultHeader.unpack(payload)
                if header.camera == uid:
                    kinds.add("face" if header.is_face_result else "pose")

    url = f"{WS}/api/v1/video?camera={uid}&landmarks=face,pose&fps=30"
    with client.websocket_connect(url) as ws:
        header, jpeg = parse(ws.receive_bytes())
        later, _ = parse(ws.receive_bytes())
    assert header["camera"] == uid
    assert header["width"] > 0 and header["height"] > 0
    # The synthetic video shows no one, so no landmarks are found
    assert header["face"] is None and header["pose"] is None
    assert jpeg[:2] == b"\xff\xd8"  # a JPEG
    assert later["timestamp"] > header["timestamp"]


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
