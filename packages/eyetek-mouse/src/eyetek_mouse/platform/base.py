"""What every pointer backend does."""

import math
import os


BUTTONS = ("left", "right", "middle")

# A pointer that moved this far (native pixels) from where the backend put
# it was moved by someone else, e.g. with a real mouse
EXTERNAL_MOTION_PX = 3


class BackendError(RuntimeError):
    """A backend can't work here (and the message says why)."""


class PointerBackend:
    """
    The system's pointer. Positions are given on a monitor (screen.Monitor),
    in its logical pixels from its top-left corner; each backend turns them
    into its own coordinates.
    """

    name = "base"

    def move(self, monitor, x, y):
        raise NotImplementedError

    def press(self, button):
        raise NotImplementedError

    def release(self, button):
        raise NotImplementedError

    def click(self, button, count=1):
        for _ in range(count):
            self.press(button)
            self.release(button)

    def scroll(self, lines):
        """Scroll by whole lines; positive is up."""
        raise NotImplementedError

    def external_motion(self):
        """Whether the pointer moved since the backend last moved it."""
        return False

    def set_monitors(self, monitors):
        """
        The monitors (screen.Monitor) changed: added, removed, moved or
        rescaled. Backends that map positions through the system's own
        layout read it again.
        """

    def close(self):
        pass

    @classmethod
    def check(cls):
        """(ok, message): whether the backend can work here, and how."""
        return True, "ready"


def wayland_session():
    """Whether the desktop is a Wayland session (by its environment)."""
    return bool(os.environ.get("WAYLAND_DISPLAY")) or (
        os.environ.get("XDG_SESSION_TYPE") == "wayland"
    )


def native_rect(monitor, rects=None):
    """
    A monitor's rectangle in a backend's native pixels. `rects` (name ->
    (x, y, width, height)) is the system's own list when the backend has
    one: the rect at the monitor's origin, else the one by its name (the
    origin is the reliable key, as Qt's screen names often aren't the
    system's). Otherwise from the monitor's geometry: Qt keeps a screen's
    origin in native pixels and scales only its size.
    """
    if rects:
        origin = (monitor.x, monitor.y)
        at_origin = [n for n, r in rects.items() if tuple(r[:2]) == origin]
        if monitor.name in at_origin or (
            not at_origin and monitor.name in rects
        ):
            return tuple(rects[monitor.name])
        if at_origin:
            return tuple(rects[at_origin[0]])
    s = monitor.scale
    return (
        monitor.x,
        monitor.y,
        round(monitor.width * s),
        round(monitor.height * s),
    )


def to_native(monitor, x, y, rects=None):
    """A point on a monitor, in native pixels."""
    rx, ry, rw, rh = native_rect(monitor, rects)
    return (
        round(rx + x * rw / monitor.width),
        round(ry + y * rh / monitor.height),
    )


class MotionWatch:
    """Notices the pointer moving without the backend."""

    def __init__(self):
        self.last = None

    def moved_to(self, point):
        self.last = point

    def check(self, point):
        if point is None:
            return False
        if self.last is None:
            self.last = point
            return False
        moved = (
            math.hypot(point[0] - self.last[0], point[1] - self.last[1])
            > EXTERNAL_MOTION_PX
        )
        self.last = point
        return moved
