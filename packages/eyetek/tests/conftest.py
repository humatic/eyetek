import gc

import pytest


@pytest.fixture
def collect_semaphores():
    """
    For tests that create multiprocessing events or queues: finalize the
    discarded ones at the end of the test. Left to a later garbage
    collection, they can be finalized while another test is registering
    semaphores, which the resource tracker doesn't support ("ResourceTracker
    called reentrantly ... might leak"). The Engine does the same after
    stopping things. (Not autouse: collecting after every test is slow.)
    """
    yield
    gc.collect()


@pytest.fixture(autouse=True)
def app_dir(tmp_path, monkeypatch):
    """
    Point the Eyetek app directory at a temporary folder so that tests never
    read or write the user's real data (calibrations, recordings, instance
    id). EYETEK_HOME covers every platform; the home directory variables are
    redirected too, for tests that unset it.
    """
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("EYETEK_HOME", str(home / "eyetek"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


def _free_port_block(size=5):
    """A base port with `size` free consecutive ports after it."""
    import random
    import socket

    for _ in range(100):
        base = random.randint(20000, 60000)
        socks = []
        try:
            for port in range(base, base + size):
                s = socket.socket()
                socks.append(s)  # closed below, even if the bind fails
                s.bind(("127.0.0.1", port))
        except OSError:
            continue
        finally:
            for s in socks:
                s.close()
        return base
    raise RuntimeError("No free port block found")


@pytest.fixture
def bus_ports(monkeypatch, collect_semaphores):
    """
    Move the ZMQ ports to a free block, so bus tests don't collide with a
    running Eyetek (or each other). Worker processes inherit the setting.
    """
    base = _free_port_block()
    monkeypatch.setenv("EYETEK_PORT_BASE", str(base))
    return base


@pytest.fixture
def video_camera(tmp_path):
    """A file-backed camera playing a short synthetic video (no face)."""
    import numpy as np

    from eyetek.camera import file_camera
    from eyetek.messages import CameraFrameHeader
    from eyetek.video_writer import StreamingVideoWriter

    path = str(tmp_path / "video.mp4")
    rng = np.random.default_rng(0)
    shape = (120, 160, 3)
    with StreamingVideoWriter(path) as writer:
        for i in range(20):
            frame = rng.integers(0, 255, shape, dtype=np.uint8)
            header = CameraFrameHeader("00" * 8, 1000 + 50 * i, "s", 0, *shape)
            writer.write(frame, header)
    return file_camera(path, name="Test video")


@pytest.fixture
def make_engine(tmp_path, bus_ports):
    """
    Make running Engines (stopped afterwards) with the given cameras, data
    in tmp_path, on a private port block.
    """
    from eyetek.common.logging import multiproc_logging
    from eyetek.engine import Engine
    from eyetek.registry import ModelRegistry
    from eyetek.settings import SettingsStore

    engines = []

    def make(cameras):
        engine = Engine(
            settings=SettingsStore(str(tmp_path / "settings.json")),
            registry=ModelRegistry(
                str(tmp_path / "calib"), str(tmp_path / "gesture")
            ),
            list_cameras=lambda: list(cameras),
            log_queue=log_queue,
        )
        engine.start()
        engines.append(engine)
        return engine

    with multiproc_logging() as log_queue:
        yield make
        for engine in engines:
            engine.stop()
