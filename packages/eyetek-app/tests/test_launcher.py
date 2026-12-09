"""
The app (offscreen, where there's no tray: so its window), with fake
children and a fake server: what it starts when, what it says, and what
the mouse quitting by itself does. Also the saved choices, and one app at
a time.
"""

import json
import logging
import signal
import subprocess
import sys
import time

import pytest

from PySide6.QtCore import QDir, QTimer
from PySide6.QtWidgets import QApplication

from eyetek_app import app as app_module
from eyetek_app import instance, prefs
from eyetek_mouse.app import EXIT_NO_POINTER

from eyetek_app.app import SERVER_BAD_SETUP, EyetekApp

from test_processes import FakeChild

# Ends an event loop that would otherwise run on, failing the test: long
# enough for any runner to get there first, however slow
SAFETY_MS = 60_000


@pytest.fixture
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def opened(monkeypatch):
    pages = []
    monkeypatch.setattr(app_module.webbrowser, "open", pages.append)
    return pages


@pytest.fixture
def make_app(qt, monkeypatch, opened):
    """An EyetekApp with fake children, a server answering when told."""
    made = []
    state = dict(answers=False, singleton=False)
    monkeypatch.setattr(
        app_module, "answers", lambda url, timeout: state["answers"]
    )
    monkeypatch.setattr(
        app_module, "singleton_taken", lambda: state["singleton"]
    )

    def make(**kwargs):
        app = EyetekApp(18080, **kwargs)
        # Its Keepers as they are (exit codes and all), with fake children
        app.server.child = FakeChild("Eyetek")
        app.mouse.child = FakeChild("Eyetek Mouse")
        app.health.start = lambda: None  # set by hand
        app.state = state
        made.append(app)
        return app

    yield make
    for app in made:
        app.shutdown()


def test_starts_the_server_then_the_web_app_and_the_mouse(make_app, opened):
    app = make_app()
    app.start()
    assert app.server.wanted and app.server.child.starts == 1
    assert app.window is not None and app.window.isVisible()  # no tray
    assert app.status() == "Starting…"
    assert not app.mouse.wanted and opened == []

    app.health.up = True
    app.tick()
    assert opened == ["http://127.0.0.1:18080/"]
    assert app.mouse.wanted and app.mouse.child.starts == 1
    assert app.status() == "Eyetek is running"
    assert app.pause_action.isEnabled()

    app.shutdown()
    assert app.mouse.child.stops == 1 and app.server.child.stops == 1


def test_at_login_no_web_app_and_a_wait_for_the_tray(make_app, opened):
    app = make_app(login=True)
    app.start()
    assert app.window is None  # the tray may come up yet
    app.health.up = True
    app.tick()
    assert opened == [] and app.mouse.wanted
    app._show_controls(app._tray_wait_until + 1)
    assert app.window is not None


def test_uses_a_server_started_elsewhere(make_app):
    app = make_app()
    app.state["answers"] = True
    app.start()
    assert app.elsewhere and not app.server.wanted
    app.health.up = True
    app.tick()
    assert app.status() == "Using an Eyetek started elsewhere"
    app.shutdown()
    assert app.server.child.stops == 0  # left running


def test_waits_for_a_server_starting_elsewhere(make_app, monkeypatch):
    app = make_app()
    app.state["singleton"] = True  # bound, but no HTTP yet
    app.start()
    assert app.elsewhere and not app.server.wanted
    assert app.status() == "Waiting for an Eyetek started elsewhere…"
    later = app._elsewhere_since + app_module.ELSEWHERE_WAIT_S + 1
    assert app.status(later) == "Eyetek runs elsewhere, not at this address"

    # Gone: start one
    app.state["singleton"] = False
    app._watch_elsewhere(app._elsewhere_since + 60)
    assert not app.elsewhere and app.server.wanted


def test_a_server_that_cant_start_isnt_started_again(make_app, caplog):
    app = make_app()
    app.start()
    app.server.child.code = SERVER_BAD_SETUP
    with caplog.at_level(logging.WARNING):
        app.tick()
    assert not app.server.wanted and app.server.child.starts == 1
    assert app.status() == "Eyetek couldn't start"
    assert "Eyetek couldn't start: see the logs" in caplog.text


def test_the_mouses_quit_tile_turns_it_off_for_now(make_app):
    app = make_app()
    app.start()
    app.health.up = True
    app.tick()
    app.mouse.child.code = 0  # Quit, chosen in its menu
    app.tick()
    assert not app.mouse.wanted and not app.mouse_action.isChecked()
    assert prefs.load().mouse  # back at the next start


def test_the_mouse_without_the_pointer_says_so(make_app):
    app = make_app()
    app.start()
    app.health.up = True
    app.tick()
    app.mouse.child.code = EXIT_NO_POINTER
    app.tick()
    assert not app.mouse.wanted and not app.mouse_action.isChecked()
    assert app.status_action.text() == (
        "Eyetek is running · Eyetek Mouse can't move the pointer here"
    )
    app.mouse_action.setChecked(True)  # asked again, after a fix
    assert app.mouse.wanted and app.mouse.failed is None
    assert prefs.load().mouse


def test_mouse_control_is_saved(make_app, app_dir):
    app = make_app()
    app.start()
    app.mouse_action.setChecked(False)
    assert json.loads((app_dir / "app.json").read_text()) == {"mouse": False}
    app.health.up = True
    app.tick()
    assert not app.mouse.wanted  # off, when the server came up
    app.mouse_action.setChecked(True)
    assert app.mouse.wanted and prefs.load().mouse


def test_pause_goes_to_the_mouse(make_app):
    app = make_app()
    sent = []
    app.mouse.child.send = sent.append
    app.pause_action.trigger()
    assert sent == ["pause"]


def test_another_launch_opens_the_web_app(make_app, opened):
    app = make_app(login=True)
    app.start()
    app.show()  # the server isn't up yet: once it is
    assert opened == []
    app.health.up = True
    app.tick()
    assert opened == ["http://127.0.0.1:18080/"]
    app.show()
    assert len(opened) == 2


def test_a_tray_coming_late_replaces_the_window(make_app, monkeypatch):
    app = make_app()
    app.start()
    assert app.window.isVisible()
    monkeypatch.setattr(
        app_module.QSystemTrayIcon, "isSystemTrayAvailable", lambda: True
    )
    app.tick()
    assert app.tray is not None and not app.window.isVisible()
    app.health.up = True
    app.tick()  # the status label lives on
    assert app.status_label.text() == "Eyetek is running"


def test_another_eyetek_starting_meanwhile_is_used(make_app):
    app = make_app()
    app.start()
    # It took the singleton port first: ours exits as "already running"
    app.state["singleton"] = True
    app.server.child.code = SERVER_BAD_SETUP
    app.tick()
    assert app.elsewhere and app.server.failed is None
    app.health.up = True
    app.tick()
    assert app.status() == "Using an Eyetek started elsewhere"


def test_quitting_lets_go_of_the_lock_before_waiting(make_app):
    lock = instance.claim()
    app = make_app(lock=lock)
    app.start()
    held = []
    app.server.child.stop = lambda: held.append(lock.isLocked())
    app.shutdown()
    assert held == [False]


def test_a_signal_before_qts_loop_runs_still_quits(make_app):
    app = make_app()
    start = app.start

    def start_then_signal():
        start()
        signal.raise_signal(QUIT_SIGNAL)  # e.g. Ctrl+C while starting

    app.start = start_then_signal
    safety = QTimer()
    safety.setSingleShot(True)
    safety.timeout.connect(lambda: app.qt.exit(1))  # the quit was lost
    safety.start(SAFETY_MS)
    try:
        assert app.run() == 0
    finally:
        safety.stop()


def test_prefs_survive_bad_files(app_dir):
    app_dir.mkdir(parents=True, exist_ok=True)
    path = app_dir / "app.json"
    for text in ("{", "[]", '{"mouse": "yes"}', '{"other": 1}'):
        path.write_text(text)
        assert prefs.load() == prefs.Prefs()
    prefs.save(prefs.Prefs(mouse=False))
    assert prefs.load() == prefs.Prefs(mouse=False)


def test_one_app_at_a_time(qt, app_dir):
    name = instance.server_name()
    # A socket's path has room for ~100 bytes on macOS
    assert len(QDir.tempPath() + "/" + name) < 100
    first = instance.claim()
    assert first is not None and instance.claim() is None
    assert not instance.ask_running(name, wait_s=0)  # no socket yet

    running = instance.Instance(name)
    asked = []
    running.opened.connect(lambda: asked.append(True))
    # Another launch: another process, as the running app answers on its
    # event loop
    code = (
        "import sys\n"
        "from PySide6.QtCore import QCoreApplication\n"
        "from eyetek_app.instance import ask_running\n"
        "app = QCoreApplication([])\n"
        f"sys.exit(0 if ask_running({name!r}, wait_s=30) else 1)\n"
    )
    other = subprocess.Popen([sys.executable, "-c", code])
    try:
        deadline = time.monotonic() + 60
        while other.poll() is None and time.monotonic() < deadline:
            qt.processEvents()
            time.sleep(0.01)
        qt.processEvents()
        assert other.poll() == 0 and asked
    finally:
        if other.poll() is None:
            other.kill()
            other.wait()
    running.close()
    first.unlock()
    assert instance.claim() is not None


# What a session ending sends; Windows has only Ctrl+C
QUIT_SIGNAL = signal.SIGINT if sys.platform == "win32" else signal.SIGTERM


@pytest.mark.parametrize("how", ["menu", "signal"])
def test_quitting_with_the_window_open(make_app, how):
    """Qt's quit() asks windows to close: the window mustn't refuse."""
    app = make_app()
    if how == "menu":
        quit = app.quit_action.trigger
    else:
        quit = lambda: signal.raise_signal(QUIT_SIGNAL)  # noqa: E731
    timers = [QTimer(), QTimer()]
    timers[0].singleShot(0, quit)
    safety = timers[1]
    safety.setSingleShot(True)
    safety.timeout.connect(lambda: app.qt.exit(1))  # quit refused
    safety.start(SAFETY_MS)
    try:
        assert app.run() == 0
    finally:
        safety.stop()  # not to fire in another test's event loop
    assert app.window is not None and not app.window.isVisible()
    assert app.server.child.stops == 1
