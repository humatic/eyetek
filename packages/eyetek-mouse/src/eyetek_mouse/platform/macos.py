"""macOS: Quartz events, through pyobjc. Needs the Accessibility permission."""

import sys

from .base import BackendError, MotionWatch, PointerBackend


NO_PERMISSION = (
    "no Accessibility permission: allow the app running Eyetek Mouse (e.g. "
    "Terminal) in System Settings > Privacy & Security > Accessibility, "
    "then start it again"
)


def _permitted(Quartz):
    """
    Whether this process may post events; if not, asks for it (the system
    shows its prompt). Without it, macOS drops the events without a word.
    """
    preflight = getattr(Quartz, "CGPreflightPostEventAccess", None)
    if preflight is None or preflight():  # before 10.15, no such permission
        return True
    request = getattr(Quartz, "CGRequestPostEventAccess", None)
    if request is not None:
        request()
    return False


class MacBackend(PointerBackend):
    name = "macos"

    def __init__(self):
        if sys.platform != "darwin":
            raise BackendError("Quartz events are macOS-only")
        try:
            import Quartz
        except ImportError as e:
            raise BackendError(f"pyobjc's Quartz isn't installed ({e})")
        if not _permitted(Quartz):
            raise BackendError(NO_PERMISSION)
        self._q = Quartz
        q = Quartz
        self._buttons = {
            "left": (
                q.kCGEventLeftMouseDown,
                q.kCGEventLeftMouseUp,
                q.kCGEventLeftMouseDragged,
                q.kCGMouseButtonLeft,
            ),
            "right": (
                q.kCGEventRightMouseDown,
                q.kCGEventRightMouseUp,
                q.kCGEventRightMouseDragged,
                q.kCGMouseButtonRight,
            ),
            "middle": (
                q.kCGEventOtherMouseDown,
                q.kCGEventOtherMouseUp,
                q.kCGEventOtherMouseDragged,
                q.kCGMouseButtonCenter,
            ),
        }
        self._pressed = []
        self._position = self._current()
        self._watch = MotionWatch()

    def _current(self):
        event = self._q.CGEventCreate(None)
        location = self._q.CGEventGetLocation(event)
        return (location.x, location.y)

    def _post(self, kind, button, click_state=None):
        q = self._q
        event = q.CGEventCreateMouseEvent(None, kind, self._position, button)
        if click_state is not None:
            q.CGEventSetIntegerValueField(
                event, q.kCGMouseEventClickState, click_state
            )
        q.CGEventPost(q.kCGHIDEventTap, event)

    def move(self, monitor, x, y):
        # Quartz's global coordinates are Qt's logical ones (points)
        self._position = (monitor.x + x, monitor.y + y)
        if self._pressed:
            _, _, dragged, button = self._buttons[self._pressed[-1]]
            self._post(dragged, button)
        else:
            q = self._q
            self._post(q.kCGEventMouseMoved, q.kCGMouseButtonLeft)
        self._watch.moved_to(self._position)

    def press(self, button):
        down, _, _, code = self._buttons[button]
        self._post(down, code, 1)
        self._pressed.append(button)

    def release(self, button):
        _, up, _, code = self._buttons[button]
        self._post(up, code, 1)
        if button in self._pressed:
            self._pressed.remove(button)

    def click(self, button, count=1):
        down, up, _, code = self._buttons[button]
        for n in range(1, count + 1):
            self._post(down, code, n)
            self._post(up, code, n)

    def scroll(self, lines):
        q = self._q
        event = q.CGEventCreateScrollWheelEvent(
            None, q.kCGScrollEventUnitLine, 1, lines
        )
        q.CGEventPost(q.kCGHIDEventTap, event)

    def external_motion(self):
        return self._watch.check(self._current())

    @classmethod
    def check(cls):
        if sys.platform != "darwin":
            return False, "macOS only"
        try:
            import Quartz
        except ImportError as e:
            return False, f"pyobjc's Quartz isn't installed ({e})"
        if not _permitted(Quartz):
            return False, NO_PERMISSION
        return True, "Quartz events, with the Accessibility permission"
