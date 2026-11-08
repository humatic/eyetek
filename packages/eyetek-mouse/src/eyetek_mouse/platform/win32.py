"""Windows: SendInput, through ctypes."""

import ctypes
import sys

from .base import BackendError, MotionWatch, PointerBackend, to_native


INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
WHEEL_DELTA = 120
BUTTON_FLAGS = {  # down, up
    "left": (0x0002, 0x0004),
    "right": (0x0008, 0x0010),
    "middle": (0x0020, 0x0040),
}
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79


def _structs():
    """SendInput's and GetMonitorInfoW's structures (winuser.h)."""
    from ctypes import wintypes

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class INPUT(ctypes.Structure):
        # The union's other members (keyboard, hardware) are no larger
        _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    return wintypes, INPUT, MOUSEINPUT, MONITORINFOEXW


def send_failed(code):
    """
    SendInput sent nothing. Input that UIPI blocks (to a window running as
    administrator) still counts as sent; a failure is the secure desktop's.
    """
    return BackendError(
        f"SendInput failed (error {code}): the lock screen or a UAC prompt "
        "is likely active"
    )


class WindowsBackend(PointerBackend):
    name = "win32"

    def __init__(self):
        if sys.platform != "win32":
            raise BackendError("SendInput is Windows-only")
        (
            self._wintypes,
            self._INPUT,
            self._MOUSEINPUT,
            self._MONITORINFOEXW,
        ) = _structs()
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._rects = self._monitor_rects()
        self._watch = MotionWatch()

    def set_monitors(self, monitors):
        self._rects = self._monitor_rects()

    def _monitor_rects(self):
        """
        Each monitor's rectangle in physical pixels, by device name. Qt 6
        names screens by their friendly names instead, so native_rect finds
        them by origin first (the same, in physical pixels, under Qt's
        per-monitor DPI awareness).
        """
        wintypes, user32 = self._wintypes, self._user32
        rects = {}
        proc_type = ctypes.WINFUNCTYPE(
            wintypes.BOOL,
            wintypes.HMONITOR,
            wintypes.HDC,
            ctypes.POINTER(wintypes.RECT),
            wintypes.LPARAM,
        )

        def found(hmonitor, hdc, rect, data):
            info = self._MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                r = info.rcMonitor
                rects[info.szDevice] = (
                    r.left,
                    r.top,
                    r.right - r.left,
                    r.bottom - r.top,
                )
            return True

        user32.EnumDisplayMonitors(None, None, proc_type(found), 0)
        return rects

    def _send(self, flags, dx=0, dy=0, data=0):
        mi = self._MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        event = self._INPUT(INPUT_MOUSE, mi)
        sent = self._user32.SendInput(
            1, ctypes.byref(event), ctypes.sizeof(event)
        )
        if sent != 1:
            raise send_failed(ctypes.get_last_error())

    def move(self, monitor, x, y):
        nx, ny = to_native(monitor, x, y, self._rects)
        metric = self._user32.GetSystemMetrics
        vx, vy = metric(SM_XVIRTUALSCREEN), metric(SM_YVIRTUALSCREEN)
        vw, vh = metric(SM_CXVIRTUALSCREEN), metric(SM_CYVIRTUALSCREEN)
        ax = round((nx - vx) * 65535 / max(1, vw - 1))
        ay = round((ny - vy) * 65535 / max(1, vh - 1))
        flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
        self._send(flags | MOUSEEVENTF_VIRTUALDESK, ax, ay)
        self._watch.moved_to((nx, ny))

    def press(self, button):
        self._send(BUTTON_FLAGS[button][0])

    def release(self, button):
        self._send(BUTTON_FLAGS[button][1])

    def scroll(self, lines):
        self._send(MOUSEEVENTF_WHEEL, data=lines * WHEEL_DELTA)

    def external_motion(self):
        point = self._wintypes.POINT()
        if not self._user32.GetCursorPos(ctypes.byref(point)):
            return False
        return self._watch.check((point.x, point.y))

    @classmethod
    def check(cls):
        if sys.platform != "win32":
            return False, "Windows only"
        return True, (
            "SendInput; windows running as administrator ignore it unless "
            "Eyetek Mouse runs as administrator too"
        )
