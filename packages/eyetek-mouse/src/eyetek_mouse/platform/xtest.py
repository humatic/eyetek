"""
X11: the XTest extension, through python-xlib. Under Wayland it goes
through XWayland, which reaches only X11 programs, so it's there only when
asked for.
"""

import os

from .base import (
    BackendError,
    MotionWatch,
    PointerBackend,
    to_native,
    wayland_session,
)


BUTTONS = {"left": 1, "middle": 2, "right": 3}
WHEEL_UP, WHEEL_DOWN = 4, 5


class XTestBackend(PointerBackend):
    name = "xtest"

    def __init__(self, display_name=None):
        try:
            from Xlib import X, display
            from Xlib.error import DisplayError
            from Xlib.ext import xtest
        except ImportError as e:
            raise BackendError(f"python-xlib isn't installed ({e})")
        self._X, self._xtest = X, xtest
        try:
            self._display = display.Display(display_name)
        except (DisplayError, OSError) as e:
            raise BackendError(f"Can't open the X display: {e}")
        if not self._display.has_extension("XTEST"):
            raise BackendError("The X server has no XTEST extension")
        self._root = self._display.screen().root
        self._rects = self._monitor_rects()
        self._watch = MotionWatch()

    def set_monitors(self, monitors):
        self._rects = self._monitor_rects()

    def _monitor_rects(self):
        """
        Each monitor's place on the root window, by RandR's name (looked up
        by origin first, see native_rect).
        """
        try:
            monitors = self._root.xrandr_get_monitors(is_active=True)
        except Exception:
            return {}
        rects = {}
        for m in monitors.monitors:
            name = self._display.get_atom_name(m.name)
            rects[name] = (m.x, m.y, m.width_in_pixels, m.height_in_pixels)
        return rects

    def move(self, monitor, x, y):
        nx, ny = to_native(monitor, x, y, self._rects)
        self._xtest.fake_input(
            self._display, self._X.MotionNotify, x=nx, y=ny, root=self._root
        )
        self._display.sync()
        self._watch.moved_to((nx, ny))

    def _button(self, button, down):
        kind = self._X.ButtonPress if down else self._X.ButtonRelease
        self._xtest.fake_input(self._display, kind, BUTTONS[button])
        self._display.sync()

    def press(self, button):
        self._button(button, True)

    def release(self, button):
        self._button(button, False)

    def scroll(self, lines):
        wheel = WHEEL_UP if lines > 0 else WHEEL_DOWN
        for _ in range(abs(lines)):
            for kind in (self._X.ButtonPress, self._X.ButtonRelease):
                self._xtest.fake_input(self._display, kind, wheel)
        self._display.sync()

    def external_motion(self):
        pointer = self._root.query_pointer()
        return self._watch.check((pointer.root_x, pointer.root_y))

    def close(self):
        self._display.close()

    @classmethod
    def check(cls):
        if not os.environ.get("DISPLAY"):
            return False, "no X display ($DISPLAY isn't set)"
        try:
            cls().close()
        except BackendError as e:
            return False, str(e)
        detail = f"X display {os.environ['DISPLAY']}, with XTEST"
        if wayland_session():
            detail += " (through XWayland: X11 apps only)"
        return True, detail
