import os
import platform
import socket
import time

import numpy as np
import pytest
import zmq

from eyetek.common import (
    ExitStackServer,
    get_now_ms,
    is_hex,
    np_load,
    np_save,
    zmq_socket,
)
from eyetek.common import system


def test_now_ms():
    before = int(time.time() * 1000)
    now = get_now_ms()
    assert isinstance(now, int)
    assert before <= now <= before + 1000


def test_is_hex():
    assert is_hex("deadBEEF")
    assert not is_hex("xyz")
    assert not is_hex(None)


@pytest.mark.parametrize("compress", [False, True])
def test_np_save_load_roundtrip(tmp_path, compress):
    path = tmp_path / "data.npz"
    np_save(path, extra={"a": 1}, compress=compress, x=np.arange(3))
    data, extra = np_load(path)
    assert extra == {"a": 1}
    assert list(data) == ["x"]
    np.testing.assert_array_equal(data["x"], np.arange(3))


def test_np_load_without_extra(tmp_path):
    path = tmp_path / "data.npz"
    np_save(path, y=np.ones(2))
    data, extra = np_load(path)
    assert extra is None
    assert list(data) == ["y"]


def test_exit_stack_server_lifecycle():
    closed = []
    server = ExitStackServer()
    with pytest.raises(RuntimeError):
        server.add_finalizer(closed.append, 1)
    with server:
        server.add_finalizer(closed.append, 1)
        with pytest.raises(RuntimeError):
            server.start()  # already started
    assert closed == [1]


def test_zmq_socket_closes_when_the_bind_fails():
    # Left open, the socket's ResourceWarning would fail a later test
    class Context(zmq.Context):
        made = None

        def socket(self, *args, **kwargs):
            self.made = super().socket(*args, **kwargs)
            return self.made

    context = Context()
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        addr = f"tcp://127.0.0.1:{taken.getsockname()[1]}"
        with pytest.raises(zmq.ZMQError):
            with zmq_socket("PUB", addr, context=context, bind=True):
                pass
    assert context.made.closed
    context.term()


def test_app_dir_override(app_dir):
    assert system.get_app_dir() == str(app_dir / "eyetek")
    assert system.get_calib_dir() == str(app_dir / "eyetek" / "calib")


@pytest.mark.skipif(platform.system() != "Linux", reason="XDG layout")
def test_app_dirs_follow_xdg(app_dir, monkeypatch):
    monkeypatch.delenv("EYETEK_HOME")
    root = system.get_app_dir()
    assert root == os.path.join(str(app_dir), ".local", "share", "eyetek")
    assert os.path.isdir(system.get_calib_dir())
    assert os.path.isdir(system.get_record_dir())
    assert os.path.isdir(system.get_gesture_dir())


def test_instance_uid_is_persistent():
    uid = system.get_instance_uid()
    assert is_hex(uid) and len(uid) == 32
    assert system.get_instance_uid() == uid


def test_platform_info():
    info = system.get_platform_info()
    assert info["instance_uid"] == system.get_instance_uid()
    assert info["instance_uid"][:6] in info["platform_name"]


def test_list_files_with_ext(tmp_path):
    for name in ("b.pt", "a.pt", "c.txt"):
        (tmp_path / name).touch()
    paths = system.list_files_with_ext(str(tmp_path), ".pt")
    assert [os.path.basename(p) for p in paths] == ["a.pt", "b.pt"]
    with pytest.raises(OSError):
        system.list_files_with_ext(str(tmp_path / "missing"), ".pt")
