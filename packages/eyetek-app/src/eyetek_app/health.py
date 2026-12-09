"""
Whether Eyetek's server answers, asked every second in a thread of its own
so that a slow answer never freezes the tray icon's menu.
"""

import logging
import threading

from eyetek_client import Eyetek


logger = logging.getLogger(__name__)

EVERY_S = 1.0
TIMEOUT_S = 2.0


def answers(url, timeout=TIMEOUT_S):
    """Whether an Eyetek server answers at the URL now."""
    with Eyetek(url, timeout=timeout) as client:
        return client.is_running()


class HealthWatch:
    """`up`: whether the server answered last time it was asked."""

    def __init__(self, url, every=EVERY_S, check=answers):
        self.url = url
        self.every = every
        self.check = check
        self.up = False
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="eyetek-health", daemon=True
        )

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.up = self.check(self.url)
            except Exception:
                logger.debug("Health check failed", exc_info=True)
                self.up = False
            self._stop.wait(self.every)
