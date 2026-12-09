"""
Linux: a virtual absolute pointer, through /dev/uinput. It works under
Wayland as well as X11, as the kernel's input devices are below both. It
needs write access to /dev/uinput (see `check`).

The desktop maps the device's range onto all its monitors: a Wayland
compositor onto its logical layout (which is Qt's geometry there), X11 onto
the root window, in native pixels.

The device can only write: it can't see where the pointer is, so it can't
tell when a real mouse moved it, and the rule that a real mouse's motion
lets go of held buttons doesn't apply with it.

Written against the kernel's interface (linux/uinput.h) directly, so that it
needs no compiled module.
"""

import os
import struct
import time

from fcntl import ioctl

from .base import BackendError, PointerBackend, native_rect, wayland_session


UINPUT_PATH = "/dev/uinput"

# linux/input-event-codes.h
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0x00, 0x01, 0x02, 0x03
SYN_REPORT = 0
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
REL_WHEEL = 0x08
ABS_X, ABS_Y = 0x00, 0x01
BUS_VIRTUAL = 0x06

BUTTONS = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE}

ABS_MAX = 65535  # the device's range covers the whole desktop
SETTLE_S = 0.2  # for the desktop to open a new device

PERMISSION_HINT = (
    "see the user guide's Eyetek Mouse section for the udev rule that "
    "allows it"
)
MODULE_HINT = "load the uinput module"

# struct input_event: struct timeval, __u16 type, __u16 code, __s32 value
EVENT = struct.Struct("llHHi")
# struct uinput_setup: struct input_id (4 x __u16), char name[80],
# __u32 ff_effects_max
SETUP = struct.Struct("4H80sI")
# struct uinput_abs_setup: __u16 code, (padding), struct input_absinfo
# (value, minimum, maximum, fuzz, flat, resolution: __s32)
ABS_SETUP = struct.Struct("Hxx6i")


def _ioc(direction, nr, size):
    return (direction << 30) | (size << 16) | (ord("U") << 8) | nr


def _iow(nr, size):
    return _ioc(1, nr, size)


UI_DEV_CREATE = _ioc(0, 1, 0)
UI_DEV_DESTROY = _ioc(0, 2, 0)
UI_DEV_SETUP = _iow(3, SETUP.size)
UI_ABS_SETUP = _iow(4, ABS_SETUP.size)
UI_SET_EVBIT = _iow(100, 4)
UI_SET_KEYBIT = _iow(101, 4)
UI_SET_RELBIT = _iow(102, 4)
UI_SET_ABSBIT = _iow(103, 4)


def monitor_rect(monitor, wayland):
    """
    A monitor's place in the space the desktop maps the device onto: Qt's
    logical geometry as it is under Wayland, native pixels under X11.
    """
    if wayland:
        return (monitor.x, monitor.y, monitor.width, monitor.height)
    return native_rect(monitor)


def desktop_rect(monitors, wayland=False):
    """The bounding box of every monitor, in that space."""
    rects = [monitor_rect(m, wayland) for m in monitors]
    left = min(r[0] for r in rects)
    top = min(r[1] for r in rects)
    right = max(r[0] + r[2] for r in rects)
    bottom = max(r[1] + r[3] for r in rects)
    return left, top, right - left, bottom - top


def _open_hint(error):
    if isinstance(error, PermissionError):
        return f"; {PERMISSION_HINT}"
    if isinstance(error, FileNotFoundError):
        return f" ({MODULE_HINT})"
    return ""


class UinputBackend(PointerBackend):
    """
    `monitors`: every monitor (screen.Monitor), as the desktop maps the
    device's range onto all of them. `wayland`: whether the desktop is a
    Wayland compositor (with Qt on its Wayland platform); by default from
    the session's environment.
    """

    name = "uinput"

    def __init__(self, monitors=(), path=UINPUT_PATH, wayland=None):
        self._wayland = wayland_session() if wayland is None else wayland
        try:
            self._fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            raise BackendError(
                f"Can't open {path}: {e.strerror}{_open_hint(e)}"
            )
        try:
            self._create()
        except OSError as e:
            os.close(self._fd)
            raise BackendError(f"Can't create a uinput device: {e}")
        self._last = (0, 0)  # the device's ABS values, as set up
        self.set_monitors(monitors)

    def _create(self):
        fd = self._fd
        ioctl(fd, UI_SET_EVBIT, EV_KEY)
        for code in BUTTONS.values():
            ioctl(fd, UI_SET_KEYBIT, code)
        ioctl(fd, UI_SET_EVBIT, EV_REL)
        ioctl(fd, UI_SET_RELBIT, REL_WHEEL)
        ioctl(fd, UI_SET_EVBIT, EV_ABS)
        for code in (ABS_X, ABS_Y):
            ioctl(fd, UI_SET_ABSBIT, code)
            ioctl(
                fd, UI_ABS_SETUP, ABS_SETUP.pack(code, 0, 0, ABS_MAX, 0, 0, 0)
            )
        name = b"Eyetek Mouse"
        ioctl(
            fd,
            UI_DEV_SETUP,
            SETUP.pack(BUS_VIRTUAL, 0x1209, 0xE7E7, 1, name, 0),
        )
        ioctl(fd, UI_DEV_CREATE)
        time.sleep(SETTLE_S)

    def set_monitors(self, monitors):
        self._desktop = (
            desktop_rect(monitors, self._wayland) if monitors else None
        )

    def _emit(self, *events):
        data = b"".join(EVENT.pack(0, 0, *e) for e in events)
        data += EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0)
        os.write(self._fd, data)

    def move(self, monitor, x, y):
        rx, ry, rw, rh = monitor_rect(monitor, self._wayland)
        nx, ny = rx + x * rw / monitor.width, ry + y * rh / monitor.height
        left, top, width, height = self._desktop or (rx, ry, rw, rh)
        ax = round((nx - left) * ABS_MAX / max(1, width - 1))
        ay = round((ny - top) * ABS_MAX / max(1, height - 1))
        ax, ay = min(max(ax, 0), ABS_MAX), min(max(ay, 0), ABS_MAX)
        if (ax, ay) == self._last:
            # The kernel drops a value equal to the device's current one,
            # and a frame left empty: after a real mouse moved the pointer,
            # it (and a press after it) would stay where the mouse put it.
            # A frame one unit off first makes this one count.
            self._emit((EV_ABS, ABS_X, ax + 1 if ax < ABS_MAX else ax - 1))
        self._emit((EV_ABS, ABS_X, ax), (EV_ABS, ABS_Y, ay))
        self._last = (ax, ay)

    def press(self, button):
        self._emit((EV_KEY, BUTTONS[button], 1))

    def release(self, button):
        self._emit((EV_KEY, BUTTONS[button], 0))

    def scroll(self, lines):
        self._emit((EV_REL, REL_WHEEL, lines))

    def close(self):
        try:
            ioctl(self._fd, UI_DEV_DESTROY)
        finally:
            os.close(self._fd)

    @classmethod
    def check(cls):
        if not os.path.exists(UINPUT_PATH):
            return (
                False,
                f"{UINPUT_PATH} doesn't exist ({MODULE_HINT})",
            )
        if not os.access(UINPUT_PATH, os.W_OK):
            return False, (
                f"no permission to write {UINPUT_PATH}; {PERMISSION_HINT}"
            )
        return True, f"{UINPUT_PATH} is writable"
