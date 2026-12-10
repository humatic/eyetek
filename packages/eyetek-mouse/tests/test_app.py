"""
The app (offscreen), with a stub for Eyetek's events and a backend that
records what it would do: quitting, monitors changing, and what the badge
says when Eyetek or tracking is wrong.
"""

import logging
import os
import queue
import signal
import sys
import time

import pytest

from PySide6.QtCore import QRect, QTimer
from PySide6.QtGui import QGuiApplication

from eyetek_client import models

from eyetek_mouse.app import MouseApp, Options, read_commands
from eyetek_mouse.core.controller import GRACE_S, Mode, Move
from eyetek_mouse.platform import BackendError
from eyetek_mouse.platform.fake import RecordingBackend

# What a service manager sends; Windows has only Ctrl+C
QUIT_SIGNAL = signal.SIGINT if sys.platform == "win32" else signal.SIGTERM


def status_event(state="running", error=None, gestures=None):
    """
    A StatusEvent, as the server sends it; `gestures`: the pipeline's
    gesture config, with a gesture camera if they're on.
    """
    config = None
    if gestures is not None:
        config = dict(tracking=dict(mode="head_eyes"), gestures=gestures)
    # As the server runs them: on, and reporting some (None: all)
    on = bool(gestures and gestures.get("enabled"))
    on = on and gestures.get("gestures") != []
    pipeline = dict(
        state=state,
        error=error,
        config=config,
        started_ms=None,
        cameras=[],
        tracking_cameras=[],
        models={},
        gesture_cameras=["cam1"] if on else [],
        gesture_model_ids=[],
        gestures=[],
        overrides=None,
        client=None,
    )
    status = dict(
        version="0.10.1",
        time_ms=0,
        public=False,
        pipeline=pipeline,
        profile=dict(id="default", name="Default", active=True),
        recording=None,
        session=None,
        jobs=[],
        ports=dict(event_sink=1, event_pub=2, public_events=3, video=4),
    )
    return models.StatusEvent.model_validate(
        dict(type="status", status=status)
    )


def position_event(timestamp, xy=(10.0, 8.0)):
    data = dict(type="position", timestamp=timestamp)
    for part in ("mixed", "eye_l", "eye_r", "head"):
        data[f"{part}_pos"] = xy
        data[f"{part}_var"] = (0.1, 0.1)
    return models.PositionEvent.model_validate(data)


def gesture_event(timestamp, gesture="PUCKER", state="ACTIVE"):
    return models.GestureEvent.model_validate(
        dict(type="gesture", timestamp=timestamp, gesture=gesture, state=state)
    )


class StubSource:
    """Source's interface, with the events put in its queue by hand."""

    def __init__(self, items=()):
        self.queue = queue.Queue()
        for item in items:
            self.queue.put(item)
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def stop_tracking_if_started(self):
        pass


class MonitorBackend(RecordingBackend):
    """A backend that maps positions per monitor, like XTest's."""

    def set_monitors(self, monitors):
        self.calls.append(("set_monitors", [m.name for m in monitors]))


@pytest.fixture
def errors(monkeypatch):
    """Exceptions raised in Qt's slots (Qt prints them, and goes on)."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: errors.append(a[1]))
    return errors


@pytest.fixture
def app():
    app = MouseApp(
        Options(backend="dry-run", start_tracking=False, overlay=False)
    )
    app.backend = RecordingBackend()
    app.source = StubSource()
    yield app
    app.timer.stop()
    app.menu.hide()
    app.tray.hide()


def later(ms, slot):
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(slot)
    timer.start(ms)
    return timer


def test_quitting_lets_go_of_a_held_button(app, errors):
    t = 100_000
    app.source = StubSource(
        [("connected", True), ("event", status_event())]
        + [("event", position_event(t - ms)) for ms in range(600, -1, -33)]
    )

    # After the face is found, gestures wait a moment to click
    def pucker():
        app.source.queue.put(("event", position_event(t + 33)))
        app.source.queue.put(("event", gesture_event(t)))

    previous = signal.getsignal(QUIT_SIGNAL)

    def before(*args):
        pass

    signal.signal(QUIT_SIGNAL, before)

    # On the app's own ticks, not wall-clock timers, so that a slow
    # machine can't make the pucker fall in the grace after the face is
    # found: pucker once that's surely over, quit once it pressed
    tick, steps = app.tick, {}

    def ticked():
        tick()
        now = time.monotonic()
        steps.setdefault("first", now)
        if "pucker" not in steps and now - steps["first"] > 2 * GRACE_S:
            steps["pucker"] = now
            pucker()
        elif "quit" not in steps and ("press", "left") in app.backend.calls:
            steps["quit"] = now
            signal.raise_signal(QUIT_SIGNAL)

    app.timer.timeout.disconnect()
    app.timer.timeout.connect(ticked)
    timers = [later(60_000, app.qt.quit)]  # in case the signal is lost
    try:
        app.run()
        assert signal.getsignal(QUIT_SIGNAL) is before  # restored
    finally:
        signal.signal(QUIT_SIGNAL, previous)
        for timer in timers:
            timer.stop()  # not to fire in another test's event loop

    calls = app.backend.calls
    assert ("press", "left") in calls
    # Still held when the signal came: let go on the way out
    assert calls[-1] == ("release", "left")
    assert calls.index(("press", "left")) < len(calls) - 1
    assert app.source.started and app.source.stopped
    assert not errors


def test_monitor_changes_reach_the_backend(app):
    app.backend = backend = MonitorBackend()
    qscreen = QGuiApplication.primaryScreen()
    qscreen.geometryChanged.emit(QRect(0, 0, 800, 600))
    qscreen.logicalDotsPerInchChanged.emit(96.0)
    assert [c[0] for c in backend.calls] == ["set_monitors"] * 2
    assert backend.calls[0][1] == [qscreen.name()]

    # A screen added later is watched too
    backend.calls.clear()
    app.qt.screenAdded.emit(qscreen)
    qscreen.geometryChanged.emit(QRect(0, 0, 800, 600))
    assert len(backend.calls) >= 2


def test_a_failing_backend_is_logged_now_and_then(app, caplog):
    app._backend_failed("SendInput failed", 0.0)
    app._backend_failed("SendInput failed", 1.0)
    app._backend_failed("Other", 1.5)
    app._backend_failed("SendInput failed", 6.0)
    logged = [r.getMessage() for r in caplog.records]
    assert logged == ["SendInput failed", "Other", "SendInput failed"]

    class Failing(RecordingBackend):
        def move(self, monitor, x, y):
            raise BackendError("can't move")

    app.backend = Failing()
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        for _ in range(60):
            app.execute([Move(1, 2)])
    assert [r.getMessage() for r in caplog.records] == ["can't move"]
    assert app.backend_error[0] == "can't move"


def badge(app, *items):
    for item in items:
        app.source.queue.put(item)
    app._drain_events(0.0)
    return app.message(app.controller.view(0.0), 0.0)


def test_the_badge_says_what_is_wrong(app):
    assert badge(app) == "Connecting to Eyetek…"
    assert badge(app, ("error", "refused")) == "Can't reach Eyetek"
    # It answers, in another version
    message = "This Eyetek (0.9.0) doesn't work with Eyetek Mouse 1.0"
    assert badge(app, ("incompatible", message)) == message
    assert app.error is None

    stopped = ("event", status_event("stopped"))
    assert badge(app, ("connected", True), stopped) == "Tracking is off"
    assert (
        badge(app, ("start_failed", "No camera connected"), stopped)
        == "Tracking is off: No camera connected"
    )
    failed = ("event", status_event("error", "The camera went away"))
    assert badge(app, failed) == "Tracking stopped: The camera went away"
    # Started by someone else since
    assert badge(app, ("event", status_event())) == "Can't see your face"
    assert app.start_error is None and app.pipeline_error is None


def test_the_badge_says_when_gestures_cant_click(app):
    found = ("event", position_event(1000))
    app.controller.tick(1.0)
    off = ("event", status_event(gestures=dict(enabled=False)))
    assert badge(app, ("connected", True), off, found) == (
        "Gestures are off: the mouse can't click"
    )
    none = ("event", status_event(gestures=dict(enabled=True, gestures=[])))
    assert badge(app, none) == (
        "No gestures are reported: the mouse can't click"
    )
    # On, but no camera detects them (no model, or not connected)
    untrained = status_event(gestures=dict(enabled=True))
    untrained.status.pipeline.gesture_cameras = []
    assert badge(app, ("event", untrained)) == (
        "No gesture model or camera: the mouse can't click"
    )
    assert app._menu_hint() == "Look at a tile until it fills"
    # A web app session runs tracking without gestures for a while
    calibrating = status_event(gestures=dict(enabled=False))
    calibrating.status.session = models.SessionInfo(owner="web", since_ms=0)
    assert badge(app, ("event", calibrating)) is None
    assert "pucker to choose it" in app._menu_hint()
    assert badge(app, ("event", untrained)) is not None
    # Paused: the gesture can't resume it
    app.controller.pause()
    assert badge(app) == "Paused · resume from the tray icon"
    app.controller.resume(0.0)
    on = ("event", status_event(gestures=dict(enabled=True)))
    assert badge(app, on) is None


def test_points_past_the_calibrated_monitor_go_to_the_one_beside(app):
    from eyetek_mouse.core.screen import Monitor

    app.monitors = [
        Monitor("Left", 0, 0, 1920, 1080, primary=True),
        Monitor("Right", 1920, 0, 1280, 1024),
    ]
    app._reconfigure()
    app.execute([Move(2000, 500), Move(100, 100), Move(5000, 5000)])
    assert app.backend.calls == [
        ("move", "Right", 80, 500),
        ("move", "Left", 100, 100),
        ("move", "Right", 1279, 1023),
    ]


def test_an_overlay_on_each_monitor(app):
    from eyetek_mouse.core.screen import Monitor

    app.with_overlays = True
    app.monitors = [
        Monitor("Left", 0, 0, 1920, 1080, primary=True),
        Monitor("Right", 1920, 0, 1280, 1024),
    ]
    app._place_overlays()
    assert [o.monitor.name for o in app.overlays] == ["Left", "Right"]
    app._reconfigure()
    app._redraw(0.0)  # the badge on the calibrated one only
    assert app.overlays[0]._message and not app.overlays[1]._message
    app.monitors = app.monitors[1:]
    app._place_overlays()
    assert [o.monitor.name for o in app.overlays] == ["Right"]
    for overlay in app.overlays:
        overlay.hide()


def test_the_zoom_opens_and_closes(app):
    from PySide6.QtGui import QPixmap

    from eyetek_mouse.core.controller import CloseZoom, OpenZoom
    from eyetek_mouse.core.targeting import zoom_layout

    # Offscreen, the screen can't be grabbed: no zoom from the controller,
    # and one asked for anyway falls back to clicking
    assert app.targeter.grab is None and not app.controller.can_zoom()
    layout = zoom_layout((400, 300), 50, 3, app.screen.area_at((0, 0)))
    app.execute([OpenZoom(layout)])
    assert not app.zoom.isVisible()

    class Grab:
        def pixmap(self, rect):
            return QPixmap(30, 30)

    app.targeter.grab = Grab()
    app.execute([OpenZoom(layout)])
    assert app.zoom.isVisible() and app.zoom.layout_ == layout
    assert app.zoom.hint == "Pucker to click · Brows up to close"
    app.execute([CloseZoom()])
    assert not app.zoom.isVisible()


def test_pages_open_on_the_server(monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.delenv("EYETEK_URL", raising=False)
    app = MouseApp(Options(backend="dry-run", overlay=False))
    app.open_page("/mouse")
    app = MouseApp(
        Options(
            url="http://host:9000/",
            token="secret",
            backend="dry-run",
            overlay=False,
        )
    )
    app.open_page("/mouse")
    assert opened == [
        "http://127.0.0.1:8080/mouse",
        "http://host:9000/mouse?token=secret",
    ]


def test_without_the_circle_its_messages_are_notifications(app):
    sent = []

    class Notifier:
        def notify(self, summary, body=""):
            sent.append(summary)

    app.notifier = Notifier()
    app.source.queue.put(("connected", True))
    app.source.queue.put(("event", status_event(gestures=dict(enabled=True))))
    app.source.queue.put(("event", position_event(1000)))
    app._drain_events(0.0)
    for _ in range(3):  # once per change, not per tick
        app._redraw(0.0)
    assert sent == []  # all's well
    app.controller.pause()
    app._redraw(0.1)
    app._redraw(0.2)
    assert sent == ["Paused · Brows up to resume, hold it for the menu"]
    app.controller.resume(0.3)
    app._redraw(0.3)
    assert sent[-1] == "Resumed"
    app.source.queue.put(("event", status_event("stopped")))
    app._drain_events(0.4)
    app._redraw(0.4)
    assert sent[-1] == "Tracking is off" and len(sent) == 3


def test_the_toolbar_shows_with_dwell_clicking_while_tracking(app):
    from eyetek_mouse.core.config import MouseConfig

    app.source.queue.put(("connected", True))
    app.source.queue.put(("event", status_event(gestures=dict(enabled=True))))
    app.source.queue.put(("event", position_event(1000)))
    app._drain_events(0.0)
    app._redraw(0.0)
    assert not app.toolbar.isVisible()  # dwell clicking is off
    app.config = MouseConfig(dwell=True)
    app.controller.configure(app.config)
    app._redraw(0.1)
    assert app.toolbar.isVisible()
    assert app.toolbar in app._own_windows()
    app.controller.pause()
    app._redraw(0.2)
    assert not app.toolbar.isVisible()


def test_under_wayland_the_controller_has_no_toolbar(app, monkeypatch):
    from PySide6.QtGui import QGuiApplication

    from eyetek_mouse.core.config import MouseConfig

    app.config = MouseConfig(dwell=True)
    monkeypatch.setattr(QGuiApplication, "platformName", lambda: "wayland")
    app._reconfigure()
    assert app.controller.view(0).toolbar is None


def test_notifications_say_what_matters_once(app):
    sent = []

    class Notifier:
        def notify(self, summary, body=""):
            sent.append(summary)

    app.notifier = Notifier()
    app.source.queue.put(("error", "refused"))
    app._drain_events(0.0)
    app._redraw(0.0)
    assert sent == ["Can't reach Eyetek"]  # at start, too
    app.source.queue.put(("connected", True))
    app.source.queue.put(("event", status_event(gestures=dict(enabled=True))))
    app.source.queue.put(("event", position_event(1000)))
    app._drain_events(0.1)
    app.controller.pause()
    app._redraw(0.1)
    # The face lost and found while paused: not paused again
    app.controller._lost = True
    app._redraw(0.2)
    app.controller._lost = False
    app._redraw(0.3)
    assert sent.count(sent[-1]) == 1 and sent[-1].startswith("Paused")


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="jeepney is Linux's"
)
def test_a_notification_refused_doesnt_stop_the_next():
    from jeepney import new_error, new_method_return

    from eyetek_mouse.ui.notify import Notifier

    class Connection:
        def __init__(self):
            self.sent, self.replies = [], []

        def send_and_get_reply(self, message, timeout):
            self.sent.append(message.body[1])  # the id it replaces
            return self.replies.pop(0)(message)

        def close(self):
            pass

    notifier = Notifier.__new__(Notifier)
    notifier._conn, notifier._last_id = Connection(), 0
    notifier._conn.replies = [
        lambda m: new_method_return(m, "u", (7,)),
        lambda m: new_error(m, "org.freedesktop.DBus.Error.Failed"),
        lambda m: new_method_return(m, "u", (9,)),
    ]
    for summary in ("a", "b", "c"):
        notifier.notify(summary)
    assert notifier._conn.sent == [0, 7, 0] and notifier._last_id == 9


def test_commands_end_with_quit_when_the_pipe_closes():
    got = []
    read, write = os.pipe()
    try:
        os.write(write, b"pause\n\nme")
        os.write(write, b"nu\n")
        os.close(write)
        read_commands(read, got.append)
    finally:
        os.close(read)
    assert got == ["pause", "", "menu", "quit"]


def test_a_command_can_come_in_pieces(monkeypatch):
    chunks = [b"pa", b"use\nme", b"nu\n", b""]
    monkeypatch.setattr(os, "read", lambda fd, n: chunks.pop(0))
    got = []
    read_commands(0, got.append)
    assert got == ["pause", "menu", "quit"]


def test_eyetek_apps_commands(app, monkeypatch, caplog):
    quits = []
    monkeypatch.setattr(app.qt, "quit", lambda: quits.append(True))
    for command in ("pause", "", "dance"):
        app.commands.put(command)
    with caplog.at_level(logging.WARNING, logger="eyetek_mouse.app"):
        app._drain_commands(time.monotonic())
    assert app.controller.mode == Mode.PAUSED
    assert "Unknown command: dance" in caplog.text

    app.commands.put("pause")
    app.commands.put("menu")
    app._drain_commands(time.monotonic())
    assert app.controller.mode == Mode.MENU

    app.commands.put("quit")
    app._drain_commands(time.monotonic())
    assert len(quits) == 1


def tracking_status(cameras, session=False):
    """Tracking running with these cameras: {uid: model id}."""
    event = status_event(gestures=dict(enabled=True))
    event.status.pipeline.tracking_cameras = list(cameras)
    event.status.pipeline.models = dict(cameras)
    if session:
        event.status.session = models.SessionInfo(owner="web", since_ms=0)
    return event


def test_without_a_calibration_the_mouse_holds_off(app):
    found = ("event", position_event(1000))
    uncalibrated = ("event", tracking_status({"cam1": "base"}))
    assert (
        badge(app, ("connected", True), uncalibrated, found)
        == "Calibrate tracking to use the mouse"
    )
    view = app.controller.view(0.0)
    assert not view.running and view.hidden
    # A calibrated camera is enough
    badge(app, ("event", tracking_status({"cam1": "base", "cam2": "c1"})))
    view = app.controller.view(0.0)
    assert view.running and not view.hidden
    # The Body mode has no positions to calibrate
    status = tracking_status({"cam1": "base"}).status
    assert MouseApp._held(status, joystick_only=True) is None


def test_during_a_web_app_session_the_mouse_holds_off_unseen(app):
    found = ("event", position_event(1000))
    calibrating = ("event", tracking_status({"cam1": "c1"}, session=True))
    # No badge either: it could cover a calibration target
    assert badge(app, ("connected", True), calibrating, found) is None
    view = app.controller.view(0.0)
    assert not view.running and view.hidden
    first = ("event", tracking_status({"cam1": "base"}, session=True))
    assert badge(app, first) is None
    # Done: back to pointing
    badge(app, ("event", tracking_status({"cam1": "c1"})))
    view = app.controller.view(0.0)
    assert view.running and not view.hidden
    # Tracking stopped meanwhile: that's what the badge says
    assert badge(app, ("event", status_event("stopped"))) == "Tracking is off"
