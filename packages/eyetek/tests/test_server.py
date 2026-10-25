import pytest

from fastapi.testclient import TestClient

from eyetek import addresses
from eyetek.api.fastapi import app
from eyetek.camera import CameraInfo, create_camera_uid, find_camera
from eyetek.server import ServerManager


# --- Addresses -------------------------------------------------------------


def test_ports_are_valid_and_distinct():
    ports = [
        addresses.SINGLETON_PORT,
        addresses.EVENT_SINK_PORT,
        addresses.EVENT_PUB_PORT,
        addresses.VIDEO_BROADCAST_PORT,
        addresses.PUBLIC_EVENTS_PORT,
        addresses.WEB_API_PORT,
    ]
    assert all(0 < p < 2**16 for p in ports)
    assert len(set(ports)) == len(ports)


def test_addresses_default_to_loopback():
    assert addresses.get_event_pub_addr() == "tcp://127.0.0.1:15576"
    assert addresses.get_event_sink_addr(public=True) == "tcp://*:15575"
    assert addresses.get_web_api_addr() == "127.0.0.1:8080"
    assert addresses.get_web_api_addr(public=True) == "0.0.0.0:8080"


def test_port_base_moves_every_port(monkeypatch):
    monkeypatch.setenv("EYETEK_PORT_BASE", "30000")
    assert addresses.get_port("singleton") == 30000
    assert addresses.get_port("public_events") == 30004
    assert addresses.get_event_sink_addr() == "tcp://127.0.0.1:30001"
    assert addresses.get_event_pub_addr() == "tcp://127.0.0.1:30002"


def test_validate_video_broadcast_addr():
    v = addresses.validate_video_broadcast_addr
    assert v("192.168.1.5") == "tcp://192.168.1.5:15577"
    assert v(" 192.168.1.5:9000 ") == "tcp://192.168.1.5:9000"


# --- Cameras ---------------------------------------------------------------


def test_camera_uid_is_deterministic():
    uid = create_camera_uid(name="Cam", vid=1, pid=2)
    assert len(uid) == 16
    assert create_camera_uid(pid=2, vid=1, name="Cam") == uid
    # None and empty values are equivalent
    assert create_camera_uid(name="Cam", path=None) == create_camera_uid(
        name="Cam", path=""
    )
    assert create_camera_uid(name="Other", vid=1, pid=2) != uid


CAMERA = CameraInfo(
    index=0,
    name="Test Cam",
    backend_code=200,
    backend_name="V4L2",
    path="/dev/video0",
    vid=1,
    pid=2,
    platform_name="test",
    camera_uid="0123456789abcdef",
)


def test_find_camera_passes_camera_info_through():
    assert find_camera(CAMERA) is CAMERA


# --- Server manager --------------------------------------------------------


def test_idle_manager_status():
    mgr = ServerManager(log_queue=None)
    status = mgr.get_status()
    assert status["streaming"] is False
    assert status["recording"] is False
    assert status["broadcasting"] is False
    assert status["event_port"] == addresses.EVENT_PUB_PORT
    with pytest.raises(RuntimeError):
        mgr.start_record()
    mgr.cleanup()  # no-op when idle


# --- HTTP API --------------------------------------------------------------


class FakeManager:
    def __init__(self):
        self.calls = []
        self.streaming = False

    def get_status(self):
        return ServerManager(log_queue=None).get_status()

    def start_stream(self):
        if self.streaming:
            raise RuntimeError("Server already started")
        self.streaming = True
        self.calls.append("start_stream")

    def stop_stream(self):
        self.calls.append("stop_stream")


@pytest.fixture
def client(monkeypatch):
    mgr = FakeManager()
    app.state.server_manager = mgr
    monkeypatch.setattr(
        "eyetek.api.fastapi.list_opencv_cameras", lambda: [CAMERA]
    )
    with TestClient(app) as client:
        client.manager = mgr
        yield client
    del app.state.server_manager


def test_api_status(client):
    r = client.get("/status")
    assert r.status_code == 200
    assert r.json()["streaming"] is False


def test_api_platform(client):
    r = client.get("/platform")
    assert r.status_code == 200
    assert len(r.json()["instance_uid"]) == 32


def test_api_cameras(client):
    r = client.get("/cameras")
    assert r.status_code == 200
    assert r.json() == [CAMERA._asdict()]


def test_api_models(client):
    r = client.get("/models")
    assert r.status_code == 200
    body = r.json()
    assert body["base"]["path"].endswith("base.pt")
    assert body["user"] == []


def test_api_runtime_errors_become_400(client):
    assert client.post("/start_stream").status_code == 200
    r = client.post("/start_stream")
    assert r.status_code == 400
    assert r.json()["detail"] == "Server already started"
    assert client.manager.calls == ["start_stream"]


def test_streaming_status_follows_camera_ready_events():
    from eyetek.server import ServerInstance

    instance = ServerInstance(cameras=[CAMERA])
    assert instance.is_streaming is False
    instance._camera_ready_events[0].set()
    assert instance.is_streaming is True
    instance._camera_ready_events[0].clear()  # e.g. the camera worker exited
    assert instance.is_streaming is False


def test_camera_worker_clears_ready_event_on_failure(
    collect_semaphores,
):
    import multiprocessing as mp

    from eyetek.camera import CameraWorker
    from eyetek.common import ZmqManager

    missing = CAMERA._replace(index=9999, backend_code=0)
    ready = mp.Event()
    ready.set()
    worker = CameraWorker(
        cam_info=missing, stop_event=mp.Event(), ready_event=ready
    )
    with ZmqManager() as zmq_mgr:
        with pytest.raises(RuntimeError, match="Cannot open camera"):
            worker.run(zmq_mgr)
    assert not ready.is_set()


def test_instance_reports_dead_workers(collect_semaphores):
    import time

    from eyetek.common.logging import multiproc_logging
    from eyetek.server import ServerInstance

    missing = CAMERA._replace(index=9999, backend_code=0)
    with multiproc_logging() as log_queue:
        instance = ServerInstance(
            cameras=[missing],
            landmark_kwargs=False,
            inference_kwargs=False,
            event_proxy=False,
            log_queue=log_queue,
        )
        instance.start()
        try:
            deadline = time.monotonic() + 30
            while not instance.dead_workers():
                assert time.monotonic() < deadline
                time.sleep(0.1)
            assert instance.dead_workers() == ["camera Test Cam"]
            assert not instance.is_streaming
        finally:
            instance.trigger_stop_event()
            instance.stop()
        assert instance.dead_workers() == []  # stopped on purpose
