import time

import numpy as np
import pytest

from eyetek.camera import (
    FILE_CAMERA_INDEX,
    CameraFrameServer,
    CameraWorker,
    file_camera,
    find_camera,
)
from eyetek.common import ZmqManager, mp_context
from eyetek.event_proxy import EventProxy, subscribe_events
from eyetek.messages import CameraFrameHeader
from eyetek.video_writer import StreamingVideoWriter


def make_video(path, n=10, fps=20, shape=(48, 64, 3)):
    rng = np.random.default_rng(0)
    with StreamingVideoWriter(path) as writer:
        for i in range(n):
            frame = rng.integers(0, 255, shape, dtype=np.uint8)
            ts = 1000 + int(1000 * i / fps)
            header = CameraFrameHeader("00" * 8, ts, "s", 0, *shape)
            writer.write(frame, header)
    return path


def test_file_camera_info(tmp_path):
    path = make_video(str(tmp_path / "a.mp4"))
    cam = file_camera(path, name="Test video")
    assert cam.index == FILE_CAMERA_INDEX
    assert cam.path == path and cam.name == "Test video"
    assert file_camera(path, name="Test video").camera_uid == cam.camera_uid
    assert find_camera("Test video", cameras=[cam]) == cam
    with pytest.raises(ValueError):
        file_camera(str(tmp_path / "missing.mp4"))


def test_file_camera_streams_in_a_loop(tmp_path, bus_ports):
    """A file camera publishes frames on the bus, rewinding at the end."""
    import threading

    path = make_video(str(tmp_path / "a.mp4"), n=10, fps=20)
    cam = file_camera(path)
    stop = mp_context.Event()
    ready = mp_context.Event()

    def run(cls, **kwargs):
        cls(stop_event=stop, **kwargs)()

    threads = [
        threading.Thread(target=run, args=(EventProxy,), daemon=True),
        threading.Thread(
            target=run,
            args=(CameraWorker,),
            kwargs=dict(cam_info=cam, ready_event=ready),
            daemon=True,
        ),
    ]
    headers = []
    with ZmqManager() as zmq_mgr, CameraFrameServer() as frames:
        socket = subscribe_events(zmq_mgr, camera_frame=True)
        for t in threads:
            t.start()
        try:
            deadline = time.monotonic() + 20
            while len(headers) < 25 and time.monotonic() < deadline:
                if socket.poll(200):
                    _, msg = socket.recv_multipart()
                    header = CameraFrameHeader.unpack(msg)
                    frame = frames.get_frame(header, copy=True)
                    assert frame.shape == (48, 64, 3)
                    headers.append(header)
        finally:
            stop.set()
            for t in threads:
                t.join(10)
    assert ready.is_set() is False  # cleared when the worker exits
    assert len(headers) >= 25  # more frames than the file holds: it looped
    assert all(h.camera == cam.camera_uid for h in headers)
    # Played at roughly the file's 20 fps, not as fast as possible
    duration = (headers[-1].timestamp - headers[0].timestamp) / 1000
    assert duration > 0.6 * (len(headers) - 1) / 20
