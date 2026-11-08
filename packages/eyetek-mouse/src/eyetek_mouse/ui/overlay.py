"""
The cursor overlay: a transparent window over the calibrated monitor that
draws the circle and the mouse's state, and lets every click through to the
windows under it.

On GNOME under Wayland, an app can't keep a window above the others, nor
place it, so there's no overlay there: the pointer itself still moves.

It repaints only what changed, and only where: a window over the whole
monitor, repainted 60 times a second, would keep the CPU and GPU busy all
day.
"""

import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

from ..core.controller import Mode
from .paint import (
    antialiased,
    badge_box,
    changed_region,
    circle_box,
    draw_badge,
    draw_cursor,
    draw_flash,
    flash_box,
    rounded,
)


logger = logging.getLogger(__name__)

# NSWindowCollectionBehavior: on every Space, and over full-screen apps
CAN_JOIN_ALL_SPACES = 1 << 0
FULL_SCREEN_AUXILIARY = 1 << 8


def overlay_supported():
    """(supported, why not): whether this desktop can show the overlay."""
    platform = QGuiApplication.platformName()
    if platform == "wayland":
        return False, (
            "under Wayland, windows can't stay above the others; the pointer "
            "moves, but the circle isn't drawn"
        )
    if platform in ("offscreen", "minimal"):
        return False, f"no display (Qt platform {platform})"
    if platform == "xcb" and x11_compositing() is False:
        return False, (
            "X11 without a compositing manager can't show a see-through "
            "window, so the circle isn't drawn (it would hide the screen); "
            "the pointer still moves"
        )
    return True, platform


def x11_compositing():
    """Whether X11 has a compositing manager; None if it can't be told."""
    try:
        from Xlib import X, display
    except ImportError:
        return None
    try:
        d = display.Display()
    except Exception:
        return None
    try:
        atom = d.intern_atom(f"_NET_WM_CM_S{d.get_default_screen()}")
        return d.get_selection_owner(atom) != X.NONE
    finally:
        d.close()


def show_while_inactive(widget):
    """
    For a Qt.Tool window, which macOS hides while its app isn't active: the
    mouse's never is (the user works in other apps). There, it's also shown
    on every Space, and over full-screen apps.
    """
    widget.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
    if sys.platform != "darwin":
        return
    try:
        import objc

        view = objc.objc_object(c_void_p=int(widget.winId()))
        view.window().setCollectionBehavior_(
            CAN_JOIN_ALL_SPACES | FULL_SCREEN_AUXILIARY
        )
    except Exception:
        logger.debug("Can't show the window on every Space", exc_info=True)


class Overlay(QWidget):
    def __init__(self):
        super().__init__()
        flags = (
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
        )
        if QGuiApplication.platformName() == "xcb":
            # Above panels and full-screen windows too
            flags |= Qt.X11BypassWindowManagerHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setWindowTitle("Eyetek Mouse")
        show_while_inactive(self)
        self._view = None
        self._config = None
        self._screen = None
        self._message = None
        self._scene = ()  # what was last asked to be drawn

    def place(self, monitor):
        self.setGeometry(monitor.x, monitor.y, monitor.width, monitor.height)

    def show_view(self, view, config, screen, message=None):
        """
        Draw `view`, repainting what changed (the circle, the flash and the
        badge, where they were and where they are); returns that region.
        """
        self._view, self._config, self._screen = view, config, screen
        self._message = message
        scene = self._describe()
        region = changed_region(self._scene, scene)
        self._scene = scene
        if not region.isEmpty():
            self.update(region)
        return region

    def resizeEvent(self, event):
        # Placed on another monitor: all of it is repainted anyway
        self._scene = self._describe()
        super().resizeEvent(event)

    def _describe(self):
        """What paintEvent draws, as (what, box) pairs."""
        view, config, screen = self._view, self._config, self._screen
        if view is None or config is None or screen is None:
            return ()
        radius = screen.mm_to_px(config.diameter_mm) / 2
        look = (config.color, config.opacity, config.crosshair, radius)
        scene = []
        if view.mode != Mode.MENU and view.cursor is not None:
            state = (
                view.lost or not view.running,
                view.mode == Mode.PAUSED or view.hands_off,
                view.pressed,
            )
            scene.append(
                (
                    ("cursor", rounded(view.cursor), state, look),
                    circle_box(view.cursor, radius),
                )
            )
        if view.flash is not None:
            x, y, age = view.flash
            scene.append(
                (
                    ("flash", rounded((x, y)), round(age, 3), look),
                    flash_box(view.flash, radius),
                )
            )
        if self._message:
            scene.append(
                (
                    ("badge", self._message, self.width()),
                    badge_box(self, self._message),
                )
            )
        return tuple(scene)

    def paintEvent(self, event):
        view, config, screen = self._view, self._config, self._screen
        if view is None or config is None or screen is None:
            return
        painter = antialiased(self)
        try:
            radius = screen.mm_to_px(config.diameter_mm) / 2
            if view.mode != Mode.MENU and view.cursor is not None:
                paused = view.mode == Mode.PAUSED or view.hands_off
                draw_cursor(
                    painter,
                    view.cursor,
                    radius,
                    config,
                    lost=view.lost or not view.running,
                    dim=paused,
                    pressed=view.pressed,
                )
            if view.flash is not None:
                draw_flash(painter, view.flash, radius, config)
            if self._message:
                draw_badge(painter, self.width(), self._message)
        finally:
            painter.end()
