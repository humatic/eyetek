import gc

import pytest

from hypothesis import settings


# The same examples on every run and every machine, so that a failure can
# always be reproduced
settings.register_profile("eyetek", derandomize=True, database=None)
settings.load_profile("eyetek")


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


# Test ports come from below the ephemeral port ranges (Linux 32768-60999,
# macOS and Windows 49152-65535), which outgoing connections take their local
# ports from: a port found free in there can go to a connection (say, an
# engine thread's to the bus) before the test binds it. The search walks the
# range from a random start, so no two tests of a run share ports, which a
# finished test's sockets and processes may still hold.
_TEST_PORTS = range(20000, 32768)
_next_test_port = None


def _free_port_block(size=5):
    """A base port with `size` free consecutive ports after it."""
    import random
    import socket

    global _next_test_port
    if _next_test_port is None:
        _next_test_port = random.randrange(_TEST_PORTS.start, _TEST_PORTS.stop)
    for _ in range(len(_TEST_PORTS) // size):
        base = _next_test_port
        if base + size > _TEST_PORTS.stop:
            base = _TEST_PORTS.start
        _next_test_port = base + size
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
def free_port():
    """A function giving a free port, a different one on each call."""
    return lambda: _free_port_block(1)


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
    in tmp_path, on a private port block. Keyword arguments go to the Engine
    (e.g. public=True).
    """
    from eyetek.common.logging import multiproc_logging
    from eyetek.engine import Engine
    from eyetek.registry import ModelRegistry
    from eyetek.settings import SettingsStore

    engines = []

    def make(cameras, **kwargs):
        engine = Engine(
            settings=SettingsStore(str(tmp_path / "settings.json")),
            registry=ModelRegistry(
                str(tmp_path / "calib"), str(tmp_path / "gesture")
            ),
            list_cameras=lambda: list(cameras),
            log_queue=log_queue,
            **kwargs,
        )
        engine.start()
        engines.append(engine)
        return engine

    with multiproc_logging() as log_queue:
        yield make
        for engine in engines:
            engine.stop()


@pytest.fixture
def make_recording(tmp_path):
    """
    A function writing synthetic recordings in the current (v3) folder
    format, with faces (not real ones) looking at a few fixed targets,
    for the gaze model's training and evaluation tests:

        make(name, cameras={uid: [h, v] degrees or None}, rows=240,
             density_source="measured", built_in=None) -> path

    Each camera gets a face per target sample; its angles of view go in
    the system block when given.
    """
    import json
    import uuid

    import numpy as np

    from eyetek.common import np_save
    from eyetek.data_loader import META_FILE_NAME

    def make(
        name,
        cameras=None,
        rows=240,
        density_source="measured",
        built_in=None,
        created_ms=1_700_000_000_000,
        seed=0,
        grid=None,
    ):
        if cameras is None:
            cameras = {"abcdef0123456789": None}
        rng = np.random.default_rng(seed)
        path = tmp_path / name
        path.mkdir(parents=True)

        # Targets: a grid in pixels (default 3x3), held in turn, sampled
        # every 50 ms
        if grid is None:
            grid = [(x, y) for y in (100, 500, 900) for x in (200, 960, 1720)]
        per = max(1, rows // len(grid))
        coords = np.array([grid[i // per] for i in range(per * len(grid))])
        n = len(coords)
        target_ts = created_ms + 50 * np.arange(n)
        np_save(
            path / "targets.npz",
            target_ts=target_ts,
            target_ts_recv=target_ts + 1,
            target_origin=np.zeros((n, 2)),
            target_coord=coords.astype(float),
            target_vel=np.zeros((n, 2)),
        )

        system_cameras = {}
        for uid, fov in cameras.items():
            landmarks = np.empty((n, 478, 3), np.float32)
            landmarks[..., :2] = rng.uniform(0.35, 0.65, (n, 478, 2))
            landmarks[..., 2] = rng.uniform(-0.05, 0.05, (n, 478))
            blendshapes = rng.uniform(0, 1, (n, 52)).astype(np.float32)
            transforms = np.tile(np.eye(4, dtype=np.float32), (n, 1, 1))
            transforms[:, :3, 3] = rng.uniform(
                [-5, -5, -60], [5, 5, -40], (n, 3)
            )
            # The camera's estimates, as tracking records them: near the
            # target (in cm, at 96 pixels per inch), give or take a little
            gaze = coords / (96 / 2.54) + rng.normal(0, 0.3, (n, 2))
            np_save(
                path / f"camera_{uid[:6]}.npz",
                face_ts=target_ts + 10,
                face_landmarks=landmarks,
                face_blendshapes=blendshapes,
                face_transforms=transforms,
                raw_ts=target_ts + 10,
                raw_eye_l_screen=gaze,
                raw_eye_r_screen=gaze,
                raw_head_screen=gaze,
            )
            info = dict(fov=None, built_in=built_in)
            if fov:
                info["fov"] = dict(
                    resolution=[640, 480], degrees=list(fov), source="manual"
                )
            system_cameras[uid] = info

        meta = dict(
            uid=uuid.uuid5(uuid.NAMESPACE_URL, name).hex,
            time_ms=created_ms,
            cameras=[
                dict(camera_uid=uid, name=f"Cam {uid[:4]}") for uid in cameras
            ],
            extra=dict(
                screen=dict(
                    physicalDotsPerInch=96.0,
                    physicalDotsPerInchSource=density_source,
                )
            ),
            system=dict(
                screen=dict(size_mm=None, source=None), cameras=system_cameras
            ),
        )
        (path / META_FILE_NAME).write_text(json.dumps(meta))
        return str(path)

    return make
