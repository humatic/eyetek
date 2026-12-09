"""Backends that move nothing: one that records, one that prints."""

import logging

from .base import PointerBackend


logger = logging.getLogger(__name__)


class RecordingBackend(PointerBackend):
    """Records every call, for tests."""

    name = "recording"

    def __init__(self):
        self.calls = []
        self.position = None
        self.moved_externally = False

    def move(self, monitor, x, y):
        self.position = (monitor.name, x, y)
        self.calls.append(("move", monitor.name, round(x), round(y)))

    def press(self, button):
        self.calls.append(("press", button))

    def release(self, button):
        self.calls.append(("release", button))

    def click(self, button, count=1):
        self.calls.append(("click", button, count))

    def scroll(self, lines):
        self.calls.append(("scroll", lines))

    def external_motion(self):
        moved, self.moved_externally = self.moved_externally, False
        return moved


class DryRunBackend(PointerBackend):
    """Logs what it would do: for trying the gestures safely."""

    name = "dry-run"

    def __init__(self):
        self._last_move = None

    def move(self, monitor, x, y):
        self._last_move = (monitor.name, round(x), round(y))
        logger.debug("move to %s (%d, %d)", *self._last_move)

    def press(self, button):
        logger.info("press %s at %s", button, self._where())

    def release(self, button):
        logger.info("release %s", button)

    def click(self, button, count=1):
        times = "double-click" if count == 2 else f"click x{count}"
        logger.info("%s %s at %s", button, times, self._where())

    def scroll(self, lines):
        logger.info("scroll %s %d", "up" if lines > 0 else "down", abs(lines))

    def _where(self):
        if self._last_move is None:
            return "?"
        name, x, y = self._last_move
        return f"{name} ({x}, {y})"
