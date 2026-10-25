"""
Physical screen information for calibration.

Training converts on-screen target positions (pixels) into centimeters, so a
calibration recording must say how many pixels make an inch. Browsers can't
measure the screen, so this combines what the client reports with what the
operating system says (via Qt, when PySide6 is installed).
"""

import logging
import os
import queue
import sys

from .common import mp_context


logger = logging.getLogger(__name__)


# Densities outside this range are taken to be bogus (e.g. a display that
# reports no physical size)
PLAUSIBLE_PPI = (40, 600)

# Assumed when the screen can't be measured: CSS's nominal 96 px per inch
FALLBACK_PPI = 96


def _query_screens(result):
    # Runs in its own process: Qt aborts the whole process (no exception)
    # when it can't reach a display
    try:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance() or QGuiApplication([])
        primary = app.primaryScreen()
        screens = []
        for s in app.screens():
            g = s.geometry()
            p = s.physicalSize()
            screens.append(
                dict(
                    name=s.name(),
                    primary=s == primary,
                    x=g.x(),
                    y=g.y(),
                    width=g.width(),
                    height=g.height(),
                    physical_width_mm=p.width(),
                    physical_height_mm=p.height(),
                    physical_dpi=s.physicalDotsPerInch(),
                    logical_dpi=s.logicalDotsPerInch(),
                    device_pixel_ratio=s.devicePixelRatio(),
                )
            )
        result.put(screens)
    except Exception as e:
        result.put(str(e))


def query_screens(timeout=10):
    """This machine's screens (via Qt), or None if they can't be queried."""
    try:
        import PySide6  # noqa: F401
    except ImportError:
        return None
    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        return None
    result = mp_context.Queue()
    proc = mp_context.Process(
        target=_query_screens, args=(result,), daemon=True
    )
    proc.start()
    try:
        screens = result.get(timeout=timeout)
    except queue.Empty:
        screens = None
    proc.join(1)
    if proc.is_alive():
        proc.terminate()
    if not isinstance(screens, list):
        logger.warning("Could not query the screens: %s", screens)
        return None
    return screens


def _plausible(ppi):
    return bool(ppi) and PLAUSIBLE_PPI[0] <= ppi <= PLAUSIBLE_PPI[1]


def describe_screen(client=None, screens=None):
    """
    The `screen` entry of a calibration recording's extra info: what the
    client reported, plus `physicalDotsPerInch` in the client's pixels (e.g.
    a browser's CSS pixels), which training uses to convert to cm.

    In order of preference, the density comes from the client itself (e.g.
    the user measured their screen), from the OS screen as wide as the
    client's (in logical pixels), from the OS's own density, or is assumed.
    `screens` defaults to querying the OS.
    """
    screen = dict(client or {})

    ppi = screen.get("physicalDotsPerInch")
    if _plausible(ppi):
        screen.setdefault("physicalDotsPerInchSource", "client")
        return screen

    css = screen.get("screen") or {}
    css_width = css.get("width")
    if screens is None:
        screens = query_screens()

    # The screen showing the client: one as wide as the client's screen,
    # preferably the one its window is on; else the primary one
    chosen = None
    if screens:
        window_x = (screen.get("window") or {}).get("x")
        same = [s for s in screens if css_width and s["width"] == css_width]
        under = [
            s
            for s in same
            if window_x is not None
            and s["x"] <= window_x < s["x"] + s["width"]
        ]
        primary = [s for s in screens if s["primary"]]
        chosen = (under or same or primary or screens)[0]

    ppi, source = None, "assumed"
    if chosen and css_width and chosen["physical_width_mm"] > 0:
        ppi = css_width / (chosen["physical_width_mm"] / 25.4)
        source = "physical_size"
    if not _plausible(ppi) and chosen and _plausible(chosen["physical_dpi"]):
        ppi, source = chosen["physical_dpi"], "os_physical_dpi"
    if not _plausible(ppi):
        logger.warning(
            "Screen size unknown; assuming %s pixels per inch", FALLBACK_PPI
        )
        ppi, source = FALLBACK_PPI, "assumed"

    screen.update(
        physicalDotsPerInch=round(float(ppi), 3),
        physicalDotsPerInchSource=source,
        osScreens=screens,
    )
    return screen
