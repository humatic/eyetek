"""
The children: stopped by closing their stdin (for real, with a child that
waits to be interrupted), and kept running after crashes, for a while.
"""

import os
import signal
import subprocess
import sys
import time

import pytest

from eyetek_app import processes
from eyetek_app.processes import BACKOFF_S, FAILURES, Child, Keeper

HERE = os.path.dirname(__file__)


@pytest.fixture
def importable(monkeypatch):
    """The children can import sleeper.py, next to this file."""
    path = os.environ.get("PYTHONPATH")
    monkeypatch.setenv(
        "PYTHONPATH", HERE + (os.pathsep + path if path else "")
    )


def wait_for(predicate, timeout=30.0):
    end = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)


def child_command(target, *args):
    return [sys.executable, "-m", "eyetek_app.child", target, *args]


def test_closing_stdin_interrupts_the_child(importable):
    process = subprocess.Popen(
        child_command("sleeper:main", "--port", "1"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready ['--port', '1']"
        process.stdin.close()
        assert process.wait(30) == 7
        assert process.stdout.read().split() == [
            "interrupted",
            "cleaned",
            "up",
        ]
    finally:
        process.kill()
        process.wait()  # not left for a later test to warn about
        process.stdout.close()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_child_stops_on_sigterm_with_its_pipe_open(importable):
    """
    As at logout, when every process of the app gets one: it quits as on
    Ctrl+C, and without Python aborting over the thread reading stdin.
    """
    process = subprocess.Popen(
        child_command("sleeper:main"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().startswith("ready")
        process.send_signal(signal.SIGTERM)
        # Then the app closes the pipe, during the cleanup
        assert process.stdout.readline().strip() == "interrupted"
        process.stdin.close()
        assert process.wait(30) == 7
        assert process.stdout.read().strip() == "cleaned up"
        assert "Fatal" not in process.stderr.read()
    finally:
        process.kill()
        process.wait()
        for pipe in (process.stdin, process.stdout, process.stderr):
            pipe.close()


def test_a_child_logs_and_stops(importable, tmp_path):
    log = tmp_path / "sleeper.log"
    child = Child("Sleeper", child_command("sleeper:main"), str(log))
    child.start()
    assert child.started and child.poll() is None
    # Until it's ready to be interrupted, it would quit another way
    wait_for(lambda: "ready" in log.read_text())
    assert child.stop() == 7
    text = log.read_text()
    assert "--- Sleeper started" in text and "interrupted" in text
    assert not child.started and child.stop() is None


def test_a_child_that_wont_quit_is_killed(tmp_path):
    code = "import time\nwhile True:\n    try: time.sleep(1)\n    except: pass"
    child = Child(
        "Stubborn", [sys.executable, "-c", code], str(tmp_path / "s.log")
    )
    child.stop_s = 0.5
    child.start()
    assert child.stop() not in (None, 0)


@pytest.mark.skipif(sys.platform == "win32", reason="process groups")
def test_killing_a_child_kills_what_it_started(tmp_path):
    """As the server's workers, which would otherwise hold the camera."""
    pid_file = tmp_path / "worker.pid"
    code = (
        "import subprocess, sys, time\n"
        "w = subprocess.Popen([sys.executable, '-c', "
        "'import time; time.sleep(60)'])\n"
        f"open({str(pid_file)!r}, 'w').write(str(w.pid))\n"
        "while True:\n"
        "    try: time.sleep(1)\n"
        "    except BaseException: pass\n"
    )
    child = Child(
        "Stubborn", [sys.executable, "-c", code], str(tmp_path / "s.log")
    )
    child.stop_s = 0.5
    child.start()
    wait_for(lambda: pid_file.exists() and pid_file.read_text())
    worker = int(pid_file.read_text())
    child.stop()

    def gone():
        try:
            os.kill(worker, 0)
        except ProcessLookupError:
            return True
        # A zombie until init reaps it, which counts as gone (Linux)
        try:
            with open(f"/proc/{worker}/stat") as f:
                return f.read().split(")")[-1].split()[0] == "Z"
        except OSError:
            return False

    wait_for(gone)


def test_logs_too_big_are_moved_aside(tmp_path):
    log = tmp_path / "big.log"
    log.write_bytes(b"x" * 20)
    Child("Big", ["true"], str(log))
    assert log.exists()  # under the limit
    processes.rotate(str(log), max_bytes=10)
    assert not log.exists() and (tmp_path / "big.log.1").exists()


def test_windowless_python_runs_children_with_a_console(monkeypatch, tmp_path):
    (tmp_path / "python.exe").write_text("")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))
    assert processes.python() == str(tmp_path / "python.exe")
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")
    assert processes.python() == "/usr/bin/python3"


class FakeChild:
    """Child's interface: exits when told to (code), starts when asked."""

    def __init__(self, name="Fake"):
        self.name = name
        self.starts = self.stops = 0
        self.code = None
        self.started = False
        self.fail_start = None

    def start(self):
        if self.fail_start:
            raise self.fail_start
        self.starts += 1
        self.started, self.code = True, None

    def poll(self):
        return self.code if self.started else None

    def stop(self):
        self.stops += 1
        self.started = False

    def forget(self):
        self.started = False


def test_keeper_restarts_after_a_crash_then_gives_up():
    child = FakeChild()
    keeper = Keeper(child)
    assert keeper.tick(0) is None  # not wanted
    keeper.want(True)
    assert keeper.tick(0) == "started" and keeper.running

    now = 0.0
    for crash in range(1, FAILURES):
        child.code = 1
        assert keeper.tick(now) == "exited" and not keeper.running
        wait = BACKOFF_S[crash - 1]
        assert keeper.tick(now + wait - 0.1) is None  # waiting
        now += wait
        assert keeper.tick(now) == "started"
    child.code = 1
    assert keeper.tick(now) == "failed"
    assert keeper.failed == "stopped with code 1" and not keeper.wanted
    assert keeper.tick(now + 100) is None
    assert child.starts == FAILURES

    keeper.want(True)  # asked again: a fresh start
    assert keeper.failed is None and keeper.tick(now + 100) == "started"


def test_crashes_far_apart_dont_add_up():
    child = FakeChild()
    keeper = Keeper(child)
    keeper.want(True)
    now = 0.0
    for _ in range(FAILURES * 2):
        keeper.tick(now)
        child.code = 1
        assert keeper.tick(now) == "exited"
        now += 100.0  # longer than WINDOW_S
    assert keeper.wanted


def test_the_mouse_quitting_by_itself_turns_it_off():
    child = FakeChild()
    keeper = Keeper(child, exit_0_is_off=True)
    keeper.want(True)
    keeper.tick(0)
    child.code = 0
    assert keeper.tick(1) == "off" and not keeper.wanted
    assert keeper.tick(2) is None and child.starts == 1


def test_stopping_isnt_a_crash():
    child = FakeChild()
    keeper = Keeper(child)
    keeper.want(True)
    keeper.tick(0)
    keeper.want(False)
    assert child.stops == 1 and keeper.tick(1) is None
    assert keeper.failed is None


def test_a_child_that_cant_start_fails():
    child = FakeChild()
    child.fail_start = FileNotFoundError("no python")
    keeper = Keeper(child)
    keeper.want(True)
    assert keeper.tick(0) == "failed"
    assert keeper.failed == "can't start: no python"
