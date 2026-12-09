"""
The app: a tray icon (a menu bar item on macOS) over Eyetek's server and
Eyetek Mouse, run as child processes. A clock every quarter second keeps
them running (see processes.Keeper), and does what's next: once the server
answers, open the web app and start the mouse.

A server may already run, started elsewhere (`eyetek serve` in a terminal,
a service): the app uses it, and leaves it be. One that holds Eyetek's
singleton port but doesn't answer yet is starting: the app waits for it
rather than start a second, which would fail.

Where the desktop has no tray (GNOME without an extension), a small window
holds the same actions: its buttons are the menu's actions, so the two
can't disagree. At login the tray may come up after the app: it waits a
moment for one before showing the window.
"""

import importlib.resources
import logging
import os
import signal
import socket
import time
import webbrowser

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMenu,
    QSizePolicy,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from eyetek.addresses import get_port
from eyetek.common.system import get_app_dir
from eyetek_mouse.app import EXIT_NO_POINTER
from eyetek_mouse.ui.tray import hide_from_dock, mouse_icon

from . import autostart, prefs
from .health import HealthWatch, answers
from .instance import Instance
from .processes import Child, Keeper, mouse_command, server_command


logger = logging.getLogger(__name__)

TICK_MS = 250
MOUSE_STOP_S = 5.0  # it lets go of buttons and quits at once
ATTACH_CHECK_S = 1.0  # a server already running answers at once
ELSEWHERE_WAIT_S = 120.0  # for a server starting elsewhere (torch loads)
TRAY_WAIT_S = 20.0  # at login, for the desktop's tray to come up
# The server's exit code for what starting again won't fix (BadInput):
# Eyetek already running, its port taken, settings from a newer Eyetek
SERVER_BAD_SETUP = 3


def app_icon():
    """Eyetek's icon, from the built web app, else the mouse's circle."""
    try:
        data = (
            importlib.resources.files("eyetek") / "webui" / "icon-192.png"
        ).read_bytes()
    except OSError:
        data = None
    if data:
        pixmap = QPixmap()
        if pixmap.loadFromData(data):
            return QIcon(pixmap)
    return mouse_icon()


def singleton_taken():
    """Whether an Eyetek server holds its singleton port (see cli.serve)."""
    try:
        with socket.create_connection(
            ("127.0.0.1", get_port("singleton")), timeout=0.5
        ):
            return True
    except OSError:
        return False


class Window(QWidget):
    """The actions as buttons, for desktops without a tray."""

    def __init__(self, icon, status, actions):
        super().__init__()
        self.setWindowTitle("Eyetek")
        self.setWindowIcon(icon)
        layout = QVBoxLayout(self)
        layout.addWidget(status)
        for action in actions:
            button = QToolButton()
            button.setDefaultAction(action)
            button.setToolButtonStyle(Qt.ToolButtonTextOnly)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            layout.addWidget(button)
        note = QLabel("Closing this window keeps Eyetek running.")
        note.setWordWrap(True)
        layout.addWidget(note)

    def closeEvent(self, event):
        # Closed by the user: nowhere else to find it, so it stays in the
        # taskbar or the dock. Not when the app quits: Qt 6's quit() asks
        # every window to close, and gives up if one won't.
        if event.spontaneous():
            event.ignore()
            self.showMinimized()


class EyetekApp:
    def __init__(self, port, login=False, instance_name=None, lock=None):
        self.qt = QApplication.instance() or QApplication([])
        self.qt.setApplicationName("Eyetek")
        self.qt.setDesktopFileName("eyetek")  # eyetek.desktop, if any
        self.qt.setQuitOnLastWindowClosed(False)
        hide_from_dock()

        self.url = f"http://127.0.0.1:{port}"
        self.login = login  # started at login: no browser, wait for a tray
        self.lock = lock  # kept until the app quits (see instance.claim)
        self.prefs = prefs.load()
        self.logs = prefs.logs_dir()
        self.server = Keeper(
            Child(
                "Eyetek",
                server_command(port),
                os.path.join(self.logs, "server.log"),
                cwd=get_app_dir(),
            ),
            final={SERVER_BAD_SETUP: "couldn't start"},
        )
        self.mouse = Keeper(
            Child(
                "Eyetek Mouse",
                mouse_command(self.url),
                os.path.join(self.logs, "mouse.log"),
                stop_s=MOUSE_STOP_S,
                cwd=get_app_dir(),
            ),
            exit_0_is_off=True,  # its menu's Quit tile
            final={EXIT_NO_POINTER: "can't move the pointer here"},
        )
        self.health = HealthWatch(self.url)
        self.elsewhere = False  # the server was started elsewhere
        self._elsewhere_since = None  # when it last answered, or was seen
        self.ready = False  # the server answered since the start
        self._open_when_ready = not login  # the web app, once it answers
        self._quitting = False

        self.instance = None
        if instance_name:
            self.instance = Instance(instance_name)
            self.instance.opened.connect(self.show)

        self.icon = app_icon()
        self.qt.setWindowIcon(self.icon)
        self._make_actions()
        self.tray = None
        self.window = None
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self._tray_wait_until = None

        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)

    def _make_actions(self):
        def action(label, slot, checkable=False):
            a = QAction(label)
            a.setCheckable(checkable)
            (a.toggled if checkable else a.triggered).connect(slot)
            return a

        self.status_action = QAction("Starting Eyetek…")
        self.status_action.setEnabled(False)
        self.open_action = action("Open Eyetek", lambda: self.open_page("/"))
        self.pause_action = action(
            "Pause or resume the mouse", lambda: self.mouse.child.send("pause")
        )
        self.mouse_action = action("Mouse control", self.set_mouse, True)
        self.mouse_action.setChecked(self.prefs.mouse)
        self.settings_action = action(
            "Mouse settings", lambda: self.open_page("/mouse")
        )
        self.login_action = action("Start at login", self.set_login, True)
        self.login_action.setChecked(autostart.is_enabled())
        self.logs_action = action("Open the logs folder", self.open_logs)
        self.quit_action = action("Quit", self.quit)
        self.actions = [
            self.open_action,
            self.pause_action,
            self.mouse_action,
            self.settings_action,
            self.login_action,
            self.logs_action,
            self.quit_action,
        ]

    # --- The tray, or the window --------------------------------------------

    def _show_controls(self, now):
        """The tray icon if there's a tray, else (after a wait) the window."""
        if self.tray is not None:
            return
        if QSystemTrayIcon.isSystemTrayAvailable():
            if self.window is not None:
                # Hidden, not dropped: the status label is its child now
                self.window.hide()
            self._make_tray()
            return
        if self.window is not None:
            return
        if self.login:
            if self._tray_wait_until is None:
                self._tray_wait_until = now + TRAY_WAIT_S
            if now < self._tray_wait_until:
                return
        self.window = Window(self.icon, self.status_label, self.actions)
        self.window.show()

    def _make_tray(self):
        self.tray = QSystemTrayIcon(self.icon)
        self.tray.setToolTip("Eyetek")
        menu = QMenu()
        menu.addAction(self.status_action)
        menu.addSeparator()
        for action in self.actions:
            menu.addAction(action)
        self._menu = menu  # kept alive
        self.tray.setContextMenu(menu)
        self.tray.show()

    # --- Running ------------------------------------------------------------

    def run(self):
        # Ctrl+C, or the session ending: quit as Quit does (Python sees
        # signals on the clock's ticks), once Qt's loop runs: before, its
        # quit() does nothing. An ignored signal (nohup's SIGHUP) stays so.
        previous = {}
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            signum = getattr(signal, name, None)  # no SIGHUP on Windows
            if signum is None or signal.getsignal(signum) == signal.SIG_IGN:
                continue
            previous[signum] = signal.signal(
                signum, lambda *a: QTimer.singleShot(0, self.quit)
            )
        try:
            self.start()
            return self.qt.exec()
        finally:
            self.shutdown()
            for signum, handler in previous.items():
                if handler is not None:
                    signal.signal(signum, handler)

    def start(self):
        try:
            autostart.refresh()  # the app may have moved since
        except OSError as e:
            logger.warning("Can't update starting at login: %s", e)
        self._attach_or_start(time.monotonic())
        self.health.start()
        self.tick()
        self.timer.start(TICK_MS)

    def _attach_or_start(self, now):
        """Use a server started elsewhere, if any, else start one."""
        try:
            answering = answers(self.url, timeout=ATTACH_CHECK_S)
        except Exception:
            answering = False
        self.elsewhere = answering or singleton_taken()
        if self.elsewhere:
            self._elsewhere_since = now
            logger.info("Using the Eyetek started elsewhere")
        else:
            self.server.want(True)

    def tick(self):
        now = time.monotonic()
        self._show_controls(now)
        if self.elsewhere:
            self._watch_elsewhere(now)
        elif self.server.tick(now) == "failed":
            self._server_failed(now)
        if self.health.up and not self.ready:
            self.ready = True
            logger.info("Eyetek answers at %s", self.url)
            if self._open_when_ready:
                self.open_page("/")
            if self.prefs.mouse:
                self.mouse.want(True)
        event = self.mouse.tick(now)
        if event == "off":
            # For now only: after a Quit chosen by looking, the next start
            # brings the mouse back (someone who can't use a mouse may have
            # no other way to)
            self._check(self.mouse_action, False)
        elif event == "failed":
            # Unticked, for a click to start it again
            self._check(self.mouse_action, False)
            self.notify(f"Eyetek Mouse {self.mouse.failed}: see the logs")
        self._update()

    def _server_failed(self, now):
        """
        Ours failed. If another Eyetek took the singleton port meanwhile
        (one started elsewhere at the same time), that's why: use it.
        """
        if singleton_taken():
            logger.info("Another Eyetek started meanwhile: using it")
            self.elsewhere, self._elsewhere_since = True, now
            self.server.failed = None
        else:
            self.notify(f"Eyetek {self.server.failed}: see the logs")

    def _watch_elsewhere(self, now):
        """A server started elsewhere that's gone: start one instead."""
        if self.health.up or singleton_taken():
            if self.health.up:
                self._elsewhere_since = now
            return
        if now - self._elsewhere_since > ATTACH_CHECK_S * 5:
            logger.info("The Eyetek started elsewhere is gone")
            self.elsewhere = False
            self.server.want(True)

    def status(self, now=None):
        """What the menu's first line says."""
        now = time.monotonic() if now is None else now
        if self.server.failed and not self.elsewhere:
            return f"Eyetek {self.server.failed}"
        if self.elsewhere:
            if self.health.up:
                return "Using an Eyetek started elsewhere"
            if now - self._elsewhere_since > ELSEWHERE_WAIT_S:
                return "Eyetek runs elsewhere, not at this address"
            return "Waiting for an Eyetek started elsewhere…"
        if not self.health.up:
            return "Eyetek isn't answering" if self.ready else "Starting…"
        return "Eyetek is running"

    def _update(self):
        text = self.status()
        if self.mouse.failed:
            text += f" · Eyetek Mouse {self.mouse.failed}"
        self.status_action.setText(text)
        self.status_label.setText(text)
        self.pause_action.setEnabled(self.mouse.running)

    def notify(self, message):
        logger.warning("%s", message)
        if self.tray is not None:
            self.tray.showMessage("Eyetek", message, self.icon)

    # --- Actions ------------------------------------------------------------

    def show(self):
        """
        Another launch asked: the web app, now or once the server answers
        (and the window, if it's what there is).
        """
        if self.window is not None and self.tray is None:
            self.window.showNormal()
            self.window.raise_()
            self.window.activateWindow()
        if self.ready:
            self.open_page("/")
        else:
            self._open_when_ready = True

    def open_page(self, path):
        webbrowser.open(self.url + path)

    def open_logs(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.logs))

    def set_mouse(self, on):
        """The menu's choice, kept for the next start."""
        if self.prefs.mouse != on:
            self.prefs.mouse = on
            prefs.save(self.prefs)
        if self.ready or not on:
            self.mouse.want(on)

    @staticmethod
    def _check(action, on):
        """Tick or untick an action without running its slot."""
        action.blockSignals(True)
        action.setChecked(on)
        action.blockSignals(False)

    def set_login(self, on):
        try:
            if on:
                autostart.enable()
            else:
                autostart.disable()
        except OSError as e:
            logger.error("Can't change starting at login: %s", e)
            self.notify(f"Can't start at login: {e}")
        self._check(self.login_action, autostart.is_enabled())

    def quit(self):
        self.qt.quit()

    def shutdown(self):
        """
        The mouse first (it lets go of buttons), then the server. Before
        waiting for them, the lock goes: a launch meanwhile starts a new
        app, which waits for this server to go (it holds the singleton
        port), rather than ask this one, gone by then.
        """
        if self._quitting:
            return
        self._quitting = True
        self.timer.stop()
        self.health.stop()
        if self.tray is not None:
            self.tray.hide()
        if self.window is not None:
            self.window.hide()
        if self.instance is not None:
            self.instance.close()
        if self.lock is not None:
            self.lock.unlock()
        self.mouse.want(False)
        if not self.elsewhere:
            self.server.want(False)


def logs_path():
    return os.path.join(prefs.logs_dir(), "app.log")
