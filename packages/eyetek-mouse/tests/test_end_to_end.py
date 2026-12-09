"""
The whole app against a real Eyetek server: `eyetek serve` on private
ports with a fresh data folder, tracking events published on its bus as
the pipeline would, and the app running (offscreen) with a backend that
records what it would do. No camera is opened.
"""

import signal
import socket
import sys
import threading
import time

import pytest

pytest.importorskip("eyetek")  # the server, from this repository

from PySide6.QtCore import QTimer  # noqa: E402

from eyetek.common import ZmqManager  # noqa: E402
from eyetek.event_proxy import send_event  # noqa: E402
from eyetek.gestures import Gesture  # noqa: E402
from eyetek.messages import (  # noqa: E402
    DiscreteGesture,
    EngineEvent,
    FilteredPosition,
)
from eyetek_client import serve  # noqa: E402

from eyetek_mouse.app import MouseApp, Options  # noqa: E402
from eyetek_mouse.doctor import FAIL, OK, WARN, check_server  # noqa: E402
from eyetek_mouse.platform.fake import RecordingBackend  # noqa: E402


def free_ports(count):
    """The first of `count` consecutive free ports."""
    for base in range(23000, 32000, 7):
        socks = []
        try:
            for port in range(base, base + count):
                s = socket.socket()
                socks.append(s)
                s.bind(("127.0.0.1", port))
            return base
        except OSError:
            continue
        finally:
            for s in socks:
                s.close()
    raise RuntimeError("No free ports")


@pytest.fixture
def server(tmp_path):
    base = free_ports(6)  # the bus's five, then HTTP
    port = base + 5
    env = dict(EYETEK_HOME=str(tmp_path / "home"), EYETEK_PORT_BASE=str(base))
    with serve(port=port, env=env, timeout=120) as client:
        yield client, base + 1  # the bus's sink


class Publisher(threading.Thread):
    """
    Publishes what a running pipeline would: positions and status all
    along, and the script's gestures, each once its `ready()` is true, so
    once the app has acted on the one before: not on a timeline, which a
    slow runner's app falls behind. `finished` is set when it all was.
    """

    def __init__(self, sink_port, status, script, finished):
        super().__init__(daemon=True)
        self.sink_port = sink_port
        self.status = dict(status)
        self.status["pipeline"] = dict(status["pipeline"], state="running")
        self.script = list(script)  # [(ready, gesture or None, state)]
        self.finished = finished
        self.done = threading.Event()

    def run(self):
        with ZmqManager() as zmq_mgr:
            sink = zmq_mgr.connect("PUB", f"tcp://127.0.0.1:{self.sink_port}")
            last_status = 0.0
            while not self.done.wait(1 / 30):
                ms = int(time.time() * 1000)
                send_event(sink, FilteredPosition(ms, *[(10.0, 8.0)] * 8))
                if time.monotonic() - last_status > 0.5:
                    last_status = time.monotonic()
                    send_event(
                        sink,
                        EngineEvent(dict(type="status", status=self.status)),
                    )
                if self.script and self.script[0][0]():
                    _, gesture, state = self.script.pop(0)
                    if gesture is None:
                        self.finished.set()
                        continue
                    # A gesture's start is detected a little after it began
                    stamp = ms - 150 if state else ms
                    send_event(
                        sink, DiscreteGesture(stamp, gesture.value, state)
                    )


def test_the_app_moves_and_clicks(server, monkeypatch):
    client, sink_port = server
    client.update_settings(dict(mouse=dict(cursor=dict(diameter_mm=40))))
    options = Options(url=client.url, backend="dry-run", start_tracking=False)
    app = MouseApp(options)
    app.backend = backend = RecordingBackend()
    calls = backend.calls
    # Qt prints what its slots (the clock's tick) raise, and goes on
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: errors.append(a[1]))
    handlers = (
        signal.getsignal(signal.SIGINT),
        signal.getsignal(signal.SIGTERM),
    )
    press, release = ("press", "left"), ("release", "left")
    double = ("click", "left", 2)

    def acting():
        # It moves the pointer, and its grace after finding the face is over
        return any(c[0] == "move" for c in calls) and (
            time.monotonic() > app.controller._grace_until
        )

    finished = threading.Event()
    publisher = Publisher(
        sink_port,
        client.status().model_dump(mode="json"),
        [
            (acting, Gesture.PUCKER, 1),
            (lambda: press in calls, Gesture.PUCKER, 0),
            (lambda: release in calls, Gesture.SMILE, 1),
            (lambda: True, Gesture.SMILE, 0),
            (lambda: double in calls, None, None),
        ],
        finished,
    )
    # Quits once the script has played out, or after long enough to say
    # it didn't (the asserts below say where it stopped)
    deadline = time.monotonic() + 120
    check = QTimer()
    check.timeout.connect(
        lambda: (
            (finished.is_set() or time.monotonic() > deadline)
            and app.qt.quit()
        )
    )
    check.start(50)
    publisher.start()
    try:
        app.run()
    finally:
        check.stop()
        publisher.done.set()
        publisher.join(5)
    assert not errors
    # Ctrl+C works again after it
    assert (
        signal.getsignal(signal.SIGINT),
        signal.getsignal(signal.SIGTERM),
    ) == handlers

    # The settings came with the events
    assert app.config.diameter_mm == 40
    # 10 cm across at 96 pixels per inch (the screen's size isn't set)
    moves = [c for c in calls if c[0] == "move"]
    assert (
        moves and abs(moves[-1][2] - 378) <= 2 and abs(moves[-1][3] - 302) <= 2
    )
    # In the script's order: the pucker's end let go (not quitting), and
    # the smile double-clicked after
    assert finished.is_set(), calls
    assert press in calls and release in calls and double in calls
    assert calls.index(press) < calls.index(release) < calls.index(double)
    assert calls.count(press) == calls.count(release) == 1


def test_doctor_checks_the_setup(server):
    client, _ = server
    checks = {c.name: c for c in check_server(client)[0]}
    assert checks["Eyetek"].status in (OK, WARN)  # versions may differ
    assert checks["Profile"].status == OK
    assert checks["Tracking"].detail.startswith("stopped")
    assert checks["Screen size"].status == WARN
    assert checks["Gestures"].status == FAIL  # off in a fresh profile

    client.update_settings(
        dict(
            gestures=dict(enabled=True),
            screen=dict(size_mm=[527, 296], source="manual"),
        )
    )
    checks = {c.name: c for c in check_server(client)[0]}
    assert checks["Screen size"].status == OK
    if not client.cameras():
        # E.g. CI: no camera to detect gestures on, so none to check
        # (test_doctor checks them, with a fake server's cameras)
        assert checks["Gestures"].status == FAIL
        assert checks["Gestures"].detail == "no camera connected"
        return
    # Nothing's trained yet
    assert checks["Left click: Pucker"].status == FAIL
    assert "not trained" in checks["Left click: Pucker"].detail
