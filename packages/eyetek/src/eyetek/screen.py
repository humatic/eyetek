"""
The screen's pixel density, for calibration.

Training converts on-screen target positions (pixels) into centimeters, so a
calibration recording must say how many of the client's pixels make an
inch. That follows from the screen's size, a setting (see ScreenSettings),
and the screen's width in the client's own pixels, which the client reports.
Without a size, CSS's nominal 96 pixels per inch is assumed.

Apps convert positions back to pixels the same way, so the density needn't
be exact: calibration adapts to it, as long as the size doesn't change
afterwards.
"""

import logging


logger = logging.getLogger(__name__)


# Assumed when the screen's size isn't set: CSS's nominal 96 px per inch
FALLBACK_PPI = 96

MM_PER_INCH = 25.4


def screen_density(screen_settings, width_px):
    """
    Pixels per inch, and where that comes from: the settings' source (e.g.
    "diagonal"), or "assumed" when the size or the width is unknown.
    """
    size_mm = screen_settings.size_mm
    if size_mm and width_px and width_px > 0:
        return width_px / (size_mm[0] / MM_PER_INCH), screen_settings.source
    return FALLBACK_PPI, "assumed"


def describe_screen(client, screen_settings):
    """
    The `screen` entry of a calibration recording's extra info: what the
    client reported about its screen and window, plus the density in the
    client's pixels (`physicalDotsPerInch`), which training uses to convert
    to cm, and its source.
    """
    screen = dict(client or {})
    width = (screen.get("screen") or {}).get("width")
    ppi, source = screen_density(screen_settings, width)
    if source == "assumed":
        logger.warning(
            "Screen size not set; assuming %s pixels per inch", FALLBACK_PPI
        )
    screen.update(
        physicalDotsPerInch=round(float(ppi), 3),
        physicalDotsPerInchSource=source,
        sizeMm=screen_settings.size_mm,
    )
    return screen
