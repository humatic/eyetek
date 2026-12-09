"""
The accessibility finder for this platform: the controls near a point.

Each finder has `find(center, radius, budget_s)`: the controls around
`center` as [(rect, kind, name)], `center`, `radius` and the rects in the
desktop's own coordinates (see screen.ScreenMap.to_native). It's a Found
list, which says whether the finder looked all around the circle in time.
"""

import concurrent.futures
import contextlib
import math
import queue
import subprocess
import sys
import threading
import time

from .base import BackendError


# A query has its budget, and this long more to answer before it's given up
GRACE_S = 0.03
SETUP_TIMEOUT_S = 5.0
# The points asked about are about this far apart (px), so that a control
# that small near the anchor is found
SAMPLE_SPACING_PX = 12


class Found(list):
    """Controls found; `complete`: all around the circle was looked at."""

    complete = True

    @classmethod
    def partial(cls, items=()):
        found = cls(items)
        found.complete = False
        return found


def finder_class(wayland=False):
    """The finder's class here, or a string saying why there's none."""
    if sys.platform.startswith("linux"):
        if wayland:
            return (
                "under Wayland, apps don't tell where their controls are on "
                "the screen"
            )
        from .a11y_atspi import AtspiFinder

        return AtspiFinder
    if sys.platform == "win32":
        from .a11y_uia import UiaFinder

        return UiaFinder
    if sys.platform == "darwin":
        from .a11y_ax import AxFinder

        return AxFinder
    return f"no accessibility finder for {sys.platform}"


def create_finder(wayland=False):
    """(finder, None), or (None, why there's none)."""
    try:
        cls = finder_class(wayland)
    except ImportError as e:  # e.g. pyobjc's frameworks missing
        return None, str(e)
    if isinstance(cls, str):
        return None, cls
    try:
        return cls(), None
    except BackendError as e:
        return None, str(e)
    except Exception as e:  # e.g. a missing system library
        return None, f"{cls.name} doesn't work here: {e}"


class ThreadedFinder:
    """
    A finder whose queries run on a thread of their own, as the system's
    API wants (UI Automation, macOS's AX API): the GUI thread waits for an
    answer with `pump()` (the app's event loop, a moment at a time), as a
    query that lands on the mouse's own windows is answered there. One
    query at a time: while one runs late (a hung app), find() gives what
    it found so far, and the next finds nothing until it's done.

    Subclasses: _setup(), _query(center, radius, deadline, found) and
    _teardown() run on the thread; _query adds (rect, kind, name) to
    `found` as it goes, and returns whether it looked all around.
    _context() wraps each query (e.g. in an autorelease pool).
    """

    name = "accessibility"

    def __init__(self):
        self.pump = lambda: time.sleep(0.002)
        self._jobs = queue.SimpleQueue()
        self._idle = threading.Event()
        self._idle.set()
        ready = concurrent.futures.Future()
        self._thread = threading.Thread(
            target=self._run, args=(ready,), name="eyetek-a11y", daemon=True
        )
        self._thread.start()
        try:
            ready.result(timeout=SETUP_TIMEOUT_S)
        except concurrent.futures.TimeoutError:
            raise BackendError(f"{self.name} didn't start")
        except BackendError:
            raise
        except Exception as e:
            raise BackendError(f"{self.name} doesn't work here: {e}")

    def find(self, center, radius, budget_s=0.06):
        if not self._idle.is_set() or not self._thread.is_alive():
            return Found.partial()  # still on a late one
        self._idle.clear()
        future = concurrent.futures.Future()
        found = []  # filled as the query goes
        deadline = time.monotonic() + budget_s
        self._jobs.put((future, center, radius, deadline, found))
        give_up = deadline + GRACE_S
        while not future.done() and time.monotonic() < give_up:
            self.pump()
        if future.done() and future.exception() is None and future.result():
            return Found(found)
        return Found.partial(list(found))

    def close(self):
        self._jobs.put(None)

    def _run(self, ready):
        try:
            self._setup()
        except BaseException as e:
            ready.set_exception(e)
            return
        ready.set_result(None)
        try:
            while (job := self._jobs.get()) is not None:
                future, center, radius, deadline, found = job
                try:
                    with self._context():
                        complete = self._query(center, radius, deadline, found)
                    future.set_result(complete)
                except Exception as e:  # find() keeps what was found
                    future.set_exception(e)
                finally:
                    self._idle.set()
        finally:
            self._teardown()

    def _setup(self):
        pass

    def _query(self, center, radius, deadline, found):
        raise NotImplementedError

    def _teardown(self):
        pass

    def _context(self):
        return contextlib.nullcontext()


def samples(center, radius, spacing=SAMPLE_SPACING_PX):
    """
    The center, then rings of points around it within the circle, about
    `spacing` apart, nearest first. Each ring goes round in an order that
    has looked on every side at any point (a query out of time has looked
    all around, if not as closely).
    """
    yield center
    rings = max(1, math.ceil(radius / spacing))
    for k in range(1, rings + 1):
        r = 0.95 * radius * k / rings
        count = max(6, math.ceil(2 * math.pi * r / spacing))
        turn = k / (rings + 1)  # rings staggered
        for slot in _spread_order(count):
            a = 2 * math.pi * (slot + turn) / count
            yield (center[0] + r * math.cos(a), center[1] + r * math.sin(a))


def _spread_order(count):
    """Slots 0..count-1, each next one in the widest gap left."""
    order, seen, i = [], set(), 0
    while len(order) < count:
        slot = round(_spread(i) * count) % count
        if slot not in seen:
            seen.add(slot)
            order.append(slot)
        i += 1
    return order


def _spread(i):
    """The van der Corput sequence: 0, 1/2, 1/4, 3/4, 1/8..."""
    value, denominator = 0.0, 1.0
    while i:
        denominator *= 2
        i, bit = divmod(i, 2)
        value += bit / denominator
    return value


def probe(module, name, timeout=20):
    """
    (ok, detail): a finder's query at the main monitor's middle, run in
    another process: a COM or Objective-C call gone wrong ends a process,
    and it's better that it's that one.
    """
    code = (
        f"from {module} import {name}\n"
        f"f = {name}()\n"
        "found = f.find((400, 300), 60, 2.0)\n"
        "f.close()\n"
        "print(len(found))\n"
    )
    try:
        run = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"{name} didn't answer in {timeout} s"
    if run.returncode != 0:
        lines = (run.stderr or "").strip().splitlines()
        why = lines[-1] if lines else f"it ended with code {run.returncode}"
        return False, f"it fails here: {why}"
    return True, "it answers"
