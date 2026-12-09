"""The threaded finder (UI Automation's and AX's shape) and the probe."""

import sys
import threading
import time
import types

import pytest

from eyetek_mouse.platform.a11y import ThreadedFinder, probe, samples
from eyetek_mouse.platform.base import BackendError

BUTTON = ((10, 10, 40, 20), "button", "OK")
# A budget no runner runs out, however slow: find() returns once answered
WAIT_S = 30


class Finder(ThreadedFinder):
    name = "test"

    def __init__(self, answer=(BUTTON,), delay=0.0, fail_setup=None):
        self.answer, self.delay, self.fail_setup = answer, delay, fail_setup
        self.threads = set()
        self.release = threading.Event()
        super().__init__()

    def _setup(self):
        if self.fail_setup:
            raise self.fail_setup

    def _query(self, center, radius, deadline, found):
        self.threads.add(threading.current_thread().name)
        if isinstance(self.answer, Exception):
            raise self.answer
        found.extend(self.answer)
        if self.delay:  # a late call, after the first finds
            self.release.wait(self.delay)
            found.append(((90, 10, 40, 20), "button", "Late"))
        return True


def test_queries_run_on_their_thread_while_the_caller_pumps():
    finder = Finder()
    pumped = []
    finder.pump = lambda: (pumped.append(1), time.sleep(0.001))
    found = finder.find((0, 0), 50, budget_s=WAIT_S)
    assert found == [BUTTON] and found.complete
    assert finder.threads == {"eyetek-a11y"}
    finder.close()


def test_a_slow_query_gives_what_it_found_and_holds_the_next_off():
    # Margins wide enough for a slow runner: a budget for its thread to
    # start in, and a late call far later than that
    finder = Finder(delay=60)
    start = time.monotonic()
    found = finder.find((0, 0), 50, budget_s=1)
    assert time.monotonic() - start < 30  # given up, not waited for
    # What it had found before the late call, said to be partial
    assert found == [BUTTON] and not found.complete
    # Still running: the next click doesn't queue behind it
    found = finder.find((0, 0), 50, budget_s=0.05)
    assert found == [] and not found.complete
    finder.release.set()
    assert finder._idle.wait(30)
    finder.delay = 0
    assert finder.find((0, 0), 50, budget_s=WAIT_S) == [BUTTON]
    finder.close()


def test_a_failing_query_finds_nothing():
    finder = Finder(answer=OSError("element went away"))
    found = finder.find((0, 0), 50, budget_s=WAIT_S)
    assert found == [] and not found.complete
    finder.answer = (BUTTON,)
    assert finder.find((0, 0), 50, budget_s=WAIT_S) == [BUTTON]
    finder.close()


def test_a_setup_that_fails_says_why():
    with pytest.raises(BackendError, match="no Accessibility permission"):
        Finder(fail_setup=BackendError("no Accessibility permission"))
    with pytest.raises(BackendError, match="doesn't work here: no COM"):
        Finder(fail_setup=OSError("no COM"))


def test_samples_cover_the_circle_closely_and_all_around_early():
    import math

    points = list(samples((100, 100), 50))
    assert points[0] == (100, 100)
    assert all(math.dist(p, (100, 100)) <= 47.5 + 1e-6 for p in points)
    # A 16 px control (4 mm) anywhere within reach has a point in it
    for cx in range(60, 141, 5):
        for cy in range(60, 141, 5):
            if math.dist((cx, cy), (100, 100)) > 40:
                continue
            assert any(
                abs(x - cx) <= 8 and abs(y - cy) <= 8 for x, y in points
            ), (cx, cy)
    # Each ring's first four points are on four sides
    outer = [p for p in points if math.dist(p, (100, 100)) > 45]
    sides = {(x > 100, y > 100) for x, y in outer[:4]}
    assert len(sides) >= 3


def test_the_probe_runs_in_another_process(tmp_path, monkeypatch):
    (tmp_path / "fake_finders.py").write_text(
        "import os\n"
        "class Good:\n"
        "    def find(self, *a): return [1, 2]\n"
        "    def close(self): pass\n"
        "class Crashing:\n"
        # As an access violation ends it (not os.abort(), which leaves a
        # crash report behind)
        "    def find(self, *a): os._exit(0xC0000005 & 0xFF)\n"
        "class Refusing:\n"
        "    def __init__(self): raise RuntimeError('no permission')\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    assert probe("fake_finders", "Good") == (True, "it answers")
    ok, why = probe("fake_finders", "Crashing")
    assert not ok and "it fails here" in why
    ok, why = probe("fake_finders", "Refusing")
    assert not ok and "no permission" in why


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' UI Automation")
def test_ui_automation_answers():  # pragma: no cover
    from eyetek_mouse.platform.a11y_uia import UiaFinder

    finder = UiaFinder()
    try:
        assert isinstance(finder.find((400, 300), 60, 2.0), list)
    finally:
        finder.close()


# --- AT-SPI's window units and time budget ----------------------------------


def test_app_windows_are_matched_to_x_windows():
    from eyetek_mouse.platform.a11y_atspi import _units

    x_rect = (100, 80, 800, 600)
    # The screen's own: identity
    units, off = _units((100, 80, 800, 600), x_rect)
    assert (units.scale, units.offset, off) == (1.0, (0.0, 0.0), 0)
    # GTK 3 or Qt at 200%: halved
    units, _ = _units((50, 40, 400, 300), x_rect)
    assert units.scale == 2 and units.to_app((300, 200)) == (150, 100)
    assert units.to_screen((60, 50, 20, 10)) == (120, 100, 40, 20)
    # GTK 4: relative to the window
    units, _ = _units((0, 0, 800, 600), x_rect)
    assert units.to_app((150, 100)) == (50, 20)
    assert units.to_screen((50, 20, 10, 10)) == (150, 100, 10, 10)
    # Another window altogether
    assert _units((0, 0, 400, 900), x_rect) is None
    assert _units((0, 0, 0, 0), x_rect) is None


def test_atspi_stops_at_its_deadline_with_what_it_found(monkeypatch):
    from eyetek_mouse.platform import a11y_atspi
    from eyetek_mouse.platform.a11y_atspi import AtspiFinder, _Units

    # Its clock, which each call moves on 2 ms: not the runner's, so a slow
    # one can't run the time out before the button is found
    now = [0.0]
    monkeypatch.setattr(
        a11y_atspi, "time", types.SimpleNamespace(monotonic=lambda: now[0])
    )
    finder = AtspiFinder.__new__(AtspiFinder)  # no bus: its calls are faked
    finder._deadline = None
    window, button = ("app", "/win"), ("app", "/ok")
    finder._window_at = lambda point: (window, _Units())

    def call():
        finder._timeout()  # as every D-Bus call does
        now[0] += 0.002

    def child_at(ref, point):
        call()
        return button if ref == window else None

    finder._child_at = child_at
    info = {
        window: (23, [0, 0], (0, 0, 800, 600)),
        button: (43, [1 << 24 | 1 << 25, 0], (40, 40, 30, 20)),
    }

    def ask(attr):
        def get(ref):
            call()
            return info[ref][attr]

        return get

    finder._role, finder._states, finder._extents = ask(0), ask(1), ask(2)
    finder._name = lambda ref: "OK"
    found = finder.find((100, 100), 50, budget_s=0.03)
    assert not found.complete  # the time ran out, by the calls' own checks
    assert found == [((40, 40, 30, 20), "button", "OK")]
    assert finder._deadline is None
