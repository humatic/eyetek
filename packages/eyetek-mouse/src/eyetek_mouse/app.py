"""
The app: Qt's event loop, with a 60 Hz clock that empties the event queue
into the controller, carries out what it asks for with the pointer
backend, and redraws the overlay and the menu.
"""

import dataclasses
import logging
import os
import queue
import signal
import sys
import threading
import time
import webbrowser

from dataclasses import dataclass
from urllib.parse import urlencode

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from .core.config import MouseConfig, gesture_label
from .core.controller import (
    Click,
    CloseMenu,
    CloseZoom,
    Controller,
    Mode,
    Move,
    OpenMenu,
    OpenPage,
    OpenZoom,
    Press,
    Quit,
    Release,
    Scroll,
)
from .core.screen import Monitor, ScreenMap, choose_monitor, px_per_cm
from .platform import BackendError, create
from .platform.base import wayland_session
from .platform.a11y import create_finder
from .source import Source, address
from .targeter import Targeter
from .ui.capture import ScreenGrab, capture_allowed, exclude_from_capture
from .ui.menu import MenuWindow
from .ui.notify import Notifier
from .ui.toolbar import ToolbarWindow
from .ui.overlay import Overlay, overlay_supported
from .ui.tray import Tray, hide_from_dock
from .ui.zoom import ZoomWindow


logger = logging.getLogger(__name__)

TICK_MS = 16
LOST_MESSAGE = "Can't see your face"
HANDS_OFF_MESSAGE = "Paused while you use the mouse"
UNCALIBRATED_MESSAGE = "Calibrate tracking to use the mouse"
SESSION_HELD = "session"  # while the web app calibrates or records
BASE_MODEL = "base"  # the model id of a camera without a calibration
RAISE_EVERY_S = 1.0  # keep the overlay above windows opened since
ERROR_SHOWN_S = 5.0
ERROR_LOGGED_EVERY_S = 5.0  # the same backend error, e.g. on every move
NATIVE_ORIGINS = ("xcb", "windows")  # Qt platforms (see core.screen)
# Qt platforms whose screen can't be grabbed, nor its controls found
NO_DESKTOP = ("offscreen", "minimal", "wayland", "wayland-egl")
# The exit code when the pointer can't be moved here (e.g. no permission):
# for Eyetek's app, which then doesn't start the mouse again and again
EXIT_NO_POINTER = 3


def grabbable_desktop(qt_platform):
    """
    Whether the screen can be grabbed and its controls found, on this Qt
    platform: not without a display, nor in a Wayland session, even with
    Qt on XWayland (whose screen holds only X11 apps' windows, and whose
    apps' controls aren't where it says).
    """
    return qt_platform not in NO_DESKTOP and not wayland_session()


@dataclass
class Options:
    url: str | None = None
    token: str | None = None
    backend: str = "auto"
    start_tracking: bool = True
    overlay: bool = True
    find_controls: bool = True  # targeting through the accessibility tree
    # Run by Eyetek's app, whose tray icon stands in for the mouse's: it
    # sends commands on stdin (see read_commands)
    controlled: bool = False


def take_stdin():
    """
    Stdin's pipe, for a thread to read, with stdin itself on the null
    device. On Windows, while a thread waits reading a pipe, any other use
    of its handle waits too: C runtimes look at the standard handles as
    their libraries load, and an import (numpy's) hangs.
    """
    fd = os.dup(sys.stdin.fileno())
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, sys.stdin.fileno())  # SetStdHandle too, on Windows
    os.close(null)
    return fd


def read_commands(fd, put):
    """
    Eyetek's app's commands, one per line ("pause" toggles, "menu" opens
    the menu), until the pipe closes: then quit, since the app quit, or
    died, and nothing else would stop the mouse. Read from the descriptor,
    not sys.stdin: a thread still waiting in sys.stdin when the mouse quits
    by itself holds its lock, and Python aborts at exit.
    """
    pending = b""
    try:
        while chunk := os.read(fd, 4096):
            *lines, pending = (pending + chunk).split(b"\n")
            for line in lines:
                put(line.decode(errors="replace").strip())
    except OSError:
        pass
    put("quit")


def qt_monitors():
    """The monitors, as Qt sees them."""
    primary = QGuiApplication.primaryScreen()
    monitors = []
    for screen in QGuiApplication.screens():
        g = screen.geometry()
        monitors.append(
            Monitor(
                name=screen.name(),
                x=g.x(),
                y=g.y(),
                width=g.width(),
                height=g.height(),
                scale=screen.devicePixelRatio(),
                primary=screen == primary,
            )
        )
    return monitors


class MouseApp:
    def __init__(self, options):
        self.options = options
        self.qt = QApplication.instance() or QApplication([])
        self.qt.setApplicationName("Eyetek Mouse")
        self.qt.setQuitOnLastWindowClosed(False)
        if options.controlled:
            hide_from_dock()

        self.url, self.token = address(options.url, options.token)
        self.monitors = qt_monitors()
        self.backend = create(
            options.backend,
            monitors=self.monitors,
            # Qt's own idea: it may run on XWayland in a Wayland session
            wayland=QGuiApplication.platformName().startswith("wayland"),
        )
        logger.info("Pointer: %s", self.backend.name)

        self.settings = {}
        self.config = MouseConfig()
        self.screen = self._screen_map()
        self.targeter = self._targeter(options)
        self.controller = Controller(
            self.screen, self._controller_config(), self.targeter
        )
        # Asked at each click: on macOS, a permission may come meanwhile
        self.controller.can_zoom = lambda: (
            self.targeter.grab is not None and capture_allowed()
        )
        self.meta = None
        self.error = None  # why Eyetek can't be reached
        self.incompatible = None  # why this Eyetek doesn't work with it
        self.start_error = None  # why tracking couldn't be started
        self.pipeline_error = None  # why tracking stopped
        self.no_gestures = None  # why tracking runs without gestures
        self.held = None  # why the mouse holds off while tracking runs
        self.backend_error = None  # (message, until)
        self._errors_logged = {}  # backend error -> when last logged
        self.last_raise = 0.0
        self._ticking = False

        # One on each monitor, as the circle goes onto all of them
        supported, why = overlay_supported()
        self.overlays = []
        self.with_overlays = options.overlay and supported
        if options.overlay and not supported:
            logger.warning("No overlay: %s", why)
        self._place_overlays()
        # Without the circle, what its badge says goes to notifications
        self.notifier = None
        self._notified = (None, None)  # (the message, the mode) notified
        if not self.with_overlays and QGuiApplication.platformName() not in (
            "offscreen",
            "minimal",
        ):
            self.notifier = Notifier()
        self.menu = MenuWindow(
            lambda item: self.controller.choose(item, time.monotonic())
        )
        self.menu.place(self.screen.monitor)
        self.zoom = ZoomWindow()
        self.toolbar = ToolbarWindow(self.controller.choose_kind)
        self.tray = Tray(
            on_pause=lambda: self.controller.toggle_pause(time.monotonic()),
            on_menu=self.controller.open_menu,
            on_settings=lambda: self.open_page("/mouse"),
            on_quit=self.qt.quit,
            shown=not options.controlled,
        )
        self.commands = queue.Queue()  # from Eyetek's app (read_commands)

        # Monitors plugged in or out, moved, resized or rescaled
        self.qt.screenAdded.connect(self._screen_added)
        self.qt.screenRemoved.connect(self._monitors_changed)
        self.qt.primaryScreenChanged.connect(self._monitors_changed)
        for qscreen in QGuiApplication.screens():
            self._watch_screen(qscreen)

        self.source = Source(
            self.url, self.token, start_tracking=options.start_tracking
        )
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)

    def _targeter(self, options):
        """What finds the controls around a click (see targeter)."""
        platform = QGuiApplication.platformName()
        desktop = grabbable_desktop(platform)
        finder = None
        if options.find_controls and not desktop and platform != "offscreen":
            logger.warning(
                "Clicks land on the crosshair: under Wayland, the controls "
                "and the screen can't be read"
            )
        if options.find_controls and desktop:
            finder, why = create_finder()
            if finder is None:
                logger.warning("No accessibility tree: %s", why)
            else:
                logger.info("Controls: %s", finder.name)
                # While a query runs elsewhere, this thread may be asked
                # about the mouse's own windows: it keeps answering
                finder.pump = lambda: QCoreApplication.processEvents(
                    QEventLoop.ExcludeUserInputEvents, 2
                )
                if hasattr(finder, "own_windows"):  # X11's: by their ids
                    finder.own_windows = lambda: {
                        int(w.winId()) for w in self._own_windows()
                    }
        grab = None
        if desktop:
            if self.config.targeting != "exact" or self.config.zoom != "never":
                capture_allowed(ask=True)  # macOS: its prompt, once
            grab = ScreenGrab(self.screen, self._own_windows)
        return Targeter(self.screen, finder, grab)

    def _own_windows(self):
        """The mouse's windows (left out of grabs and of the finder's)."""
        return [*self.overlays, self.menu, self.zoom, self.toolbar]

    # --- Running ------------------------------------------------------------

    def run(self):
        # Ctrl+C, or a service manager stopping it: quit cleanly, letting go
        # of any button held (Python sees signals on the clock's ticks).
        # The handlers before are back afterwards, e.g. in tests.
        previous = {}
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, self._quit_on_signal)
        self.source.start()
        if self.options.controlled:
            threading.Thread(
                target=read_commands,
                args=(take_stdin(), self.commands.put),
                name="eyetek-commands",
                daemon=True,
            ).start()
        self.timer.start(TICK_MS)
        try:
            return self.qt.exec()
        finally:
            try:
                self.shutdown()
            finally:
                for signum, handler in previous.items():
                    if handler is not None:  # None: not set from Python
                        signal.signal(signum, handler)

    def _quit_on_signal(self, *args):
        self.qt.quit()

    def shutdown(self):
        self.timer.stop()
        self.controller.release_all()
        self.execute(self.controller.drain())
        self.source.stop()
        self.source.stop_tracking_if_started()
        self.backend.close()
        if self.targeter.finder is not None:
            self.targeter.finder.close()
        if self.notifier is not None:
            self.notifier.close()
        self.tray.hide()

    def tick(self):
        if self._ticking:  # e.g. a finder's wait answering events
            return
        self._ticking = True
        try:
            self._tick()
        finally:
            self._ticking = False

    def _tick(self):
        now = time.monotonic()
        self._drain_commands(now)
        self._drain_events(now)
        try:
            if self.backend.external_motion():
                self.controller.on_external_motion(now)
        except Exception:
            logger.debug("Can't read the pointer", exc_info=True)
        self.execute(self.controller.tick(now))
        self._redraw(now)

    # --- Events -------------------------------------------------------------

    def _drain_commands(self, now):
        while True:
            try:
                command = self.commands.get_nowait()
            except queue.Empty:
                return
            if command == "pause":
                self.controller.toggle_pause(now)
            elif command == "menu":
                self.controller.open_menu()
            elif command == "quit":
                self.qt.quit()
            elif command:
                logger.warning("Unknown command: %s", command)

    def _drain_events(self, now):
        while True:
            try:
                kind, value = self.source.queue.get_nowait()
            except Exception:
                return
            if kind == "event":
                self._event(value, now)
            elif kind == "meta":
                self.meta = value
            elif kind == "connected":
                self.controller.set_connected(value)
                if value:
                    # An incompatible server stays so until its settings
                    # parse (see _event): its stream may come up first
                    self.error = None
            elif kind == "error":
                if value != self.error:
                    logger.warning("Eyetek: %s", value)
                self.error, self.incompatible = value, None
            elif kind == "incompatible":
                if value != self.incompatible:
                    logger.error("%s", value)
                self.error, self.incompatible = None, value
            elif kind == "start_failed":
                self.start_error = value

    def _event(self, event, now):
        kind = event.type if hasattr(event, "type") else None
        if kind == "position":
            self.controller.on_position(event.timestamp, event.mixed_pos, now)
        elif kind == "joystick":
            self.controller.on_joystick(event.timestamp, event.velocity, now)
        elif kind == "gesture":
            self.controller.on_gesture(
                event.gesture, event.state == "ACTIVE", event.timestamp, now
            )
        elif kind == "status":
            pipeline = event.status.pipeline
            if pipeline.state != "stopped":
                self.start_error = None  # someone started it
            self.pipeline_error = (
                (pipeline.error or "an error")
                if pipeline.state == "error"
                else None
            )
            # A web app session (calibration, recording) runs tracking
            # without gestures, for a while: not the profile's doing
            self.no_gestures = (
                None if event.status.session else self._no_gestures(pipeline)
            )
            joystick_only = self._joystick_only(pipeline)
            self.held = self._held(event.status, joystick_only)
            self.controller.set_tracking(
                pipeline.state == "running" and self.held is None,
                joystick_only,
                hidden=self.held is not None,
            )
        elif kind == "settings":
            self.incompatible = None  # its events fit, after all
            self.settings = event.settings.model_dump(mode="json")
            self.config = MouseConfig.from_settings(self.settings)
            self._reconfigure()

    def _joystick_only(self, pipeline):
        """Whether the tracking mode has no positions (e.g. Body)."""
        tracking = pipeline.config.tracking if pipeline.config else None
        if tracking is None or tracking.weights is not None or not self.meta:
            return False
        mode = next(
            (m for m in self.meta.track_modes if m.id == tracking.mode), None
        )
        return mode is not None and mode.weights is None

    @staticmethod
    def _held(status, joystick_only):
        """
        Why the mouse holds off while tracking runs, if it does: during a
        web app session (calibrating, recording), whose targets the circle
        would get in the way of, and without a tracking calibration, as the
        base model alone points too far off to use.
        """
        pipeline = status.pipeline
        if pipeline.state != "running":
            return None
        if status.session is not None:
            return SESSION_HELD
        uncalibrated = pipeline.tracking_cameras and all(
            pipeline.models.get(uid, BASE_MODEL) == BASE_MODEL
            for uid in pipeline.tracking_cameras
        )
        if uncalibrated and not joystick_only:
            return UNCALIBRATED_MESSAGE
        return None

    @staticmethod
    def _no_gestures(pipeline):
        """Why tracking runs without detecting gestures, if it does."""
        if pipeline.state != "running" or pipeline.gesture_cameras:
            return None
        gestures = pipeline.config.gestures if pipeline.config else None
        if gestures is None or not gestures.enabled:
            return "Gestures are off"
        if gestures.gestures == []:
            return "No gestures are reported"
        return "No gesture model or camera"

    def _watch_screen(self, qscreen):
        qscreen.geometryChanged.connect(self._monitors_changed)
        qscreen.logicalDotsPerInchChanged.connect(self._monitors_changed)

    def _screen_added(self, qscreen):
        self._watch_screen(qscreen)
        self._monitors_changed()

    def _monitors_changed(self, *args):
        monitors = qt_monitors()
        if not monitors:
            return  # between two: keep the last ones
        self.monitors = monitors
        # Backends that map positions to their own coordinates per monitor
        self.backend.set_monitors(self.monitors)
        self._place_overlays()
        self._reconfigure()

    def _place_overlays(self):
        if not self.with_overlays:
            return
        while len(self.overlays) > len(self.monitors):
            overlay = self.overlays.pop()
            overlay.hide()
            overlay.deleteLater()
        while len(self.overlays) < len(self.monitors):
            self.overlays.append(Overlay())
        for overlay, monitor in zip(self.overlays, self.monitors):
            overlay.place(monitor)
            overlay.show()
            if not getattr(overlay, "excluded", False):
                exclude_from_capture(overlay)

    def _screen_map(self):
        monitor, found = choose_monitor(self.monitors, self.config.monitor)
        if not found:
            logger.warning(
                "No monitor named %r; using %s",
                self.config.monitor,
                monitor.name,
            )
        return ScreenMap(
            monitor,
            px_per_cm(self.settings, monitor.width),
            tuple(self.monitors),
            # Where Qt scales only the monitors' sizes, not their origins
            native_origins=QGuiApplication.platformName() in NATIVE_ORIGINS,
        )

    def _reconfigure(self):
        screen = self._screen_map()
        if screen.monitor != self.screen.monitor:
            self.menu.place(screen.monitor)
        self.screen = self.targeter.screen = screen
        if self.targeter.grab is not None:
            self.targeter.grab.screen = screen
        self.controller.configure(self._controller_config(), screen)

    def _controller_config(self):
        """
        The settings, as the controller can use them here: Wayland can't
        place the toolbar, so there's none there (dwell clicks are left
        clicks).
        """
        if QGuiApplication.platformName().startswith("wayland"):
            return dataclasses.replace(self.config, dwell_toolbar=False)
        return self.config

    # --- Intents ------------------------------------------------------------

    def execute(self, intents):
        for intent in intents:
            try:
                self._execute(intent)
            except BackendError as e:
                self._backend_failed(str(e), time.monotonic())

    def _backend_failed(self, message, now):
        """
        Show a backend's error, and log it unless it just was: it may fail
        on every tick (e.g. while the lock screen is up).
        """
        last = self._errors_logged.get(message)
        if last is None or now - last >= ERROR_LOGGED_EVERY_S:
            self._errors_logged[message] = now
            logger.error("%s", message)
        self.backend_error = (message, now + ERROR_SHOWN_S)

    def _move(self, x, y):
        """To a point from the calibrated monitor's corner, on any monitor."""
        self.backend.move(*self.screen.locate((x, y)))

    def _execute(self, intent):
        b = self.backend
        if isinstance(intent, Move):
            self._move(intent.x, intent.y)
        elif isinstance(intent, Press):
            self._move(intent.x, intent.y)
            b.press(intent.button)
        elif isinstance(intent, Release):
            b.release(intent.button)
        elif isinstance(intent, Click):
            self._move(intent.x, intent.y)
            b.click(intent.button, intent.count)
        elif isinstance(intent, Scroll):
            b.scroll(intent.lines)
        elif isinstance(intent, OpenMenu):
            self.menu.hint = self._menu_hint()
            self.menu.open()
        elif isinstance(intent, CloseMenu):
            self.menu.hide()
        elif isinstance(intent, OpenZoom):
            self._open_zoom(intent.layout)
        elif isinstance(intent, CloseZoom):
            self.zoom.hide()
        elif isinstance(intent, OpenPage):
            self.open_page(intent.path)
        elif isinstance(intent, Quit):
            self.qt.quit()

    def _open_zoom(self, layout):
        grab = self.targeter.grab
        pixmap = None
        if grab is not None:
            x, y, span = layout.source
            pixmap = grab.pixmap((x, y, span, span))
        if pixmap is None:
            # Nothing to show: the click goes to the likeliest control
            logger.warning("Can't grab the screen for the zoom")
            self.controller.zoom_failed(time.monotonic())
            self.execute(self.controller.drain())
            return
        self.zoom.hint = self._zoom_hint()
        self.zoom.show_zoom(layout, pixmap, self.screen)

    def _zoom_hint(self):
        parts = []
        left = self.config.bindings.get("left_click")
        if left:
            parts.append(f"{gesture_label(left)} to click")
        pause = self.config.bindings.get("pause")
        if pause:
            parts.append(f"{gesture_label(pause)} to close")
        return " · ".join(parts)

    def open_page(self, path):
        url = self.url + path
        if self.token:
            url += "?" + urlencode(dict(token=self.token))
        webbrowser.open(url)

    # --- Drawing ------------------------------------------------------------

    def _redraw(self, now):
        view = self.controller.view(now)
        self.tray.set_paused(view.mode == Mode.PAUSED)
        if view.mode == Mode.MENU:
            self.menu.show_view(view, self.config, self.screen)
        elif view.mode == Mode.ZOOM:
            self.zoom.show_view(view, self.config, self.screen)
        self._show_toolbar(view)
        if self.overlays:
            message = self.message(view, now)
            for overlay in self.overlays:
                # The badge on the calibrated monitor, with the menu
                here = overlay.monitor == self.screen.monitor
                overlay.show_view(
                    view, self.config, self.screen, message if here else None
                )
        else:
            self._notify(view, now)
        if now - self.last_raise > RAISE_EVERY_S:
            # Above windows opened since: the toolbar, the circle over it
            # (it lets clicks through to it), and the menu or zoom on top
            self.last_raise = now
            if self.toolbar.isVisible():
                self.toolbar.raise_()
            for overlay in self.overlays:
                overlay.raise_()
            if view.mode == Mode.MENU:
                self.menu.raise_()
            elif view.mode == Mode.ZOOM:
                self.zoom.raise_()

    def _show_toolbar(self, view):
        """Dwell clicking's toolbar, while tracking (Wayland can't place
        it, so not there)."""
        shown = (
            view.toolbar is not None
            and view.mode in (Mode.TRACKING, Mode.ZOOM)
            and not view.hidden
            and not QGuiApplication.platformName().startswith("wayland")
        )
        if shown:
            self.toolbar.place(view.toolbar, self.screen.monitor)
            self.toolbar.show_view(view, self.config)
            if not self.toolbar.isVisible():
                self.toolbar.show()
                self.last_raise = 0.0  # raised in order, at once
        elif self.toolbar.isVisible():
            self.toolbar.hide()

    def _notify(self, view, now):
        """
        Notify what the badge would say, when it changes (but for the face
        lost a moment, and a real mouse in use: they come and go, and the
        user sees them anyway); and the mouse resuming.
        """
        if self.notifier is None:
            return
        message = self.message(view, now)
        if message in (LOST_MESSAGE, HANDS_OFF_MESSAGE):
            message = None
        last_message, last_mode = self._notified
        if (message, view.mode) == self._notified:
            return
        self._notified = (message, view.mode)
        if message and message != last_message:
            self.notifier.notify(message)
        elif last_mode == Mode.PAUSED and view.mode == Mode.TRACKING:
            self.notifier.notify("Resumed")

    def message(self, view, now):
        """The overlay's badge, if any."""
        if self.backend_error and now < self.backend_error[1]:
            return self.backend_error[0]
        if not view.connected:
            if self.incompatible:
                return self.incompatible
            return (
                "Can't reach Eyetek" if self.error else "Connecting to Eyetek…"
            )
        if not view.running:
            if self.pipeline_error:
                return f"Tracking stopped: {self.pipeline_error}"
            if self.held == SESSION_HELD:
                return None  # the badge could cover a calibration target
            if self.held:
                return self.held
            if self.start_error:
                return f"Tracking is off: {self.start_error}"
            return "Tracking is off"
        if view.mode == Mode.PAUSED:
            pause = self.config.bindings.get("pause")
            if pause and not self.no_gestures:
                return (
                    f"Paused · {gesture_label(pause)} to resume, "
                    "hold it for the menu"
                )
            return "Paused · resume from the tray icon"
        if view.hands_off:
            return HANDS_OFF_MESSAGE
        if view.lost:
            return LOST_MESSAGE
        if self.no_gestures and any(self.config.bindings.values()):
            return f"{self.no_gestures}: the mouse can't click"
        return None

    def _menu_hint(self):
        hint = "Look at a tile until it fills"
        if self.no_gestures:
            return hint
        left = self.config.bindings.get("left_click")
        if left:
            hint += f", or {gesture_label(left).lower()} to choose it"
        pause = self.config.bindings.get("pause")
        if pause:
            hint += f" · {gesture_label(pause)} closes the menu"
        return hint


def run(options):
    try:
        app = MouseApp(options)
    except BackendError as e:
        logger.error("Can't move the pointer here: %s", e)
        logger.error("Run `eyetek-mouse doctor` for details")
        return EXIT_NO_POINTER
    return app.run()
