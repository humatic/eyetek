"""
Grabbing the screen around a click, for pixel snapping and the zoom,
without the mouse's own windows on it.
"""

import ctypes
import functools
import logging
import sys
import time

import numpy as np

from PySide6.QtGui import QGuiApplication, QImage


def image_to_rgb(image):
    """A QImage as an (H, W, 3) uint8 RGB array."""
    image = image.convertToFormat(QImage.Format_RGB888)
    width, height = image.width(), image.height()
    if not width or not height:
        return np.zeros((0, 0, 3), np.uint8)
    data = np.frombuffer(image.constBits(), np.uint8)
    rows = data[: height * image.bytesPerLine()].reshape(
        height, image.bytesPerLine()
    )
    return rows[:, : width * 3].reshape(height, width, 3).copy()


logger = logging.getLogger(__name__)

# After hiding the mouse's windows, a compositor draws the screen again
# without them within a frame or two
HIDDEN_WAIT_S = 0.05
# Windows: a window with this display affinity is left out of captures
# (Windows 10 version 2004, build 19041, and later; before, the value
# blacks it out of them instead)
WDA_EXCLUDEFROMCAPTURE = 0x11
EXCLUDE_FROM_CAPTURE_BUILD = 19041


@functools.cache
def windows_build():
    """Windows' build (RtlGetVersion: compatibility shims don't hide it)."""
    from ctypes import wintypes as w

    class OSVERSIONINFOW(ctypes.Structure):
        _fields_ = [
            ("dwOSVersionInfoSize", w.DWORD),
            ("dwMajorVersion", w.DWORD),
            ("dwMinorVersion", w.DWORD),
            ("dwBuildNumber", w.DWORD),
            ("dwPlatformId", w.DWORD),
            ("szCSDVersion", w.WCHAR * 128),
        ]

    info = OSVERSIONINFOW()
    info.dwOSVersionInfoSize = ctypes.sizeof(info)
    get_version = ctypes.WinDLL("ntdll").RtlGetVersion
    get_version.argtypes = (ctypes.POINTER(OSVERSIONINFOW),)
    get_version.restype = ctypes.c_long
    return info.dwBuildNumber if get_version(ctypes.byref(info)) == 0 else 0


def exclude_from_capture(widget):
    """
    Leave a window out of the screen's captures, where the system can
    (Windows): then grabs needn't hide it. Whether it worked, also kept as
    `widget.excluded`. It also leaves it out of screen recordings.
    """
    widget.excluded = False
    if sys.platform != "win32":
        return False
    try:
        if windows_build() < EXCLUDE_FROM_CAPTURE_BUILD:
            return False
        from ctypes import wintypes as w

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_affinity = user32.SetWindowDisplayAffinity
        set_affinity.argtypes, set_affinity.restype = (w.HWND, w.DWORD), w.BOOL
        hwnd = int(widget.winId())  # creates the native window if needed
        widget.excluded = bool(set_affinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        logger.debug("Can't leave a window out of captures", exc_info=True)
    return widget.excluded


def capture_allowed(ask=False):
    """
    Whether the screen may be grabbed. macOS needs the Screen Recording
    permission; without it, a grab shows only the wallpaper. `ask`: ask
    for it if not (macOS shows its prompt once, and lists the app in its
    settings, where it's allowed from then on).
    """
    if sys.platform != "darwin":
        return True
    try:
        import Quartz

        if Quartz.CGPreflightScreenCaptureAccess():
            return True
        if ask:
            Quartz.CGRequestScreenCaptureAccess()
        return False
    except Exception:
        return False


def grab_origin(qscreen, local):
    """
    Where QScreen.grabWindow(0, x, y...) is to grab a point on its screen
    (`local`, from the screen's corner): Qt's cocoa platform takes global
    coordinates, its xcb and windows ones the screen's own.
    """
    if QGuiApplication.platformName() == "cocoa":
        g = qscreen.geometry()
        return (g.x() + local[0], g.y() + local[1])
    return local


def qscreen_for(monitor):
    """The QScreen a monitor (screen.Monitor) came from."""
    for qscreen in QGuiApplication.screens():
        g = qscreen.geometry()
        if (qscreen.name(), g.x(), g.y()) == (
            monitor.name,
            monitor.x,
            monitor.y,
        ):
            return qscreen
    return None


class ScreenGrab:
    """
    Grabs the screen in a rect of the controller's pixels (the part on
    the monitor its middle is on), without the mouse's own windows:
    `windows()` lists them; those the system can't leave out of a grab are
    hidden a moment.
    """

    def __init__(self, screen, windows=lambda: ()):
        self.screen = screen
        self.windows = windows

    def __call__(self, rect):
        """(RGB array, the rect it shows), or None."""
        grabbed = self._grab(rect)
        if grabbed is None:
            return None
        pixmap, shown = grabbed
        return image_to_rgb(pixmap.toImage()), shown

    def pixmap(self, rect):
        """The QPixmap of `rect`, or None."""
        grabbed = self._grab(rect)
        return None if grabbed is None else grabbed[0]

    def _grab(self, rect):
        if not capture_allowed():
            return None
        x, y, w, h = rect
        screen = self.screen
        middle = (x + w / 2, y + h / 2)
        ax, ay, aw, ah = screen.area_at(middle)
        x0, y0 = max(x, ax), max(y, ay)
        x1, y1 = min(x + w, ax + aw), min(y + h, ay + ah)
        if x1 - x0 < 1 or y1 - y0 < 1:
            return None
        monitor, _, _ = screen.locate(middle)
        qscreen = qscreen_for(monitor)
        if qscreen is None:
            return None
        lx0, ly0, _ = screen.on_monitor((x0, y0), monitor)
        lx1, ly1, _ = screen.on_monitor((x1, y1), monitor)
        hidden = [
            window
            for window in self.windows()
            if window.isVisible() and not getattr(window, "excluded", False)
        ]
        for window in hidden:
            window.hide()
        try:
            if hidden:
                QGuiApplication.sync()
                time.sleep(HIDDEN_WAIT_S)
            gx, gy = grab_origin(qscreen, (lx0, ly0))
            pixmap = qscreen.grabWindow(
                0,
                round(gx),
                round(gy),
                round(lx1 - lx0),
                round(ly1 - ly0),
            )
        finally:
            for window in hidden:
                window.show()
        if pixmap.isNull():
            return None
        return pixmap, (x0, y0, x1 - x0, y1 - y0)
