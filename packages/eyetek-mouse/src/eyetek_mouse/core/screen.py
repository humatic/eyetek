"""
Where on the screen: Eyetek's positions are in cm from the top-left corner
of the screen tracking was calibrated on; the mouse works in that monitor's
pixels (logical pixels, as Qt and web pages count them, which calibration
used too).
"""

import math

from dataclasses import dataclass

# As Eyetek's calibration assumes when the screen's size isn't set: CSS's
# nominal 96 pixels per inch
FALLBACK_PX_PER_CM = 96 / 2.54


@dataclass(frozen=True)
class Monitor:
    """A monitor, in logical desktop coordinates (as Qt reports them)."""

    name: str
    x: int
    y: int
    width: int
    height: int
    scale: float = 1.0  # device pixels per logical pixel
    primary: bool = False

    def describe(self):
        primary = ", main" if self.primary else ""
        return (
            f"{self.name}: {self.width}x{self.height} at "
            f"({self.x}, {self.y}), scale {self.scale:g}{primary}"
        )


def choose_monitor(monitors, name=None):
    """
    The monitor named `name` (exactly, else ignoring case), else the main
    one. Returns (monitor, whether `name` was found); None if there are
    none.
    """
    if not monitors:
        return None, False
    if name:
        for test in (
            lambda m: m.name == name,
            lambda m: m.name.casefold() == name.casefold(),
        ):
            found = [m for m in monitors if test(m)]
            if found:
                return found[0], True
    main = [m for m in monitors if m.primary] or list(monitors)
    return main[0], not name


def px_per_cm(settings, width_px):
    """
    Pixels per cm on a monitor `width_px` logical pixels wide, from the
    screen's size in the settings (a dict), else 96 pixels per inch.
    """
    size = ((settings or {}).get("screen") or {}).get("size_mm")
    if size and size[0] > 0 and width_px > 0:
        return width_px / (size[0] / 10)
    return FALLBACK_PX_PER_CM


@dataclass(frozen=True)
class ScreenMap:
    """Positions (cm) to pixels on one monitor, relative to its corner."""

    monitor: Monitor
    px_per_cm: float

    @property
    def size(self):
        return (self.monitor.width, self.monitor.height)

    def to_px(self, xy_cm):
        return (xy_cm[0] * self.px_per_cm, xy_cm[1] * self.px_per_cm)

    def mm_to_px(self, mm):
        return mm / 10 * self.px_per_cm

    def px_to_mm(self, px):
        return px / self.px_per_cm * 10

    def clamp(self, point):
        w, h = self.size
        return (
            min(max(point[0], 0.0), w - 1.0),
            min(max(point[1], 0.0), h - 1.0),
        )

    def is_near(self, point, margin):
        """Whether a point is on the monitor, or within `margin` px of it."""
        w, h = self.size
        x, y = point
        return -margin <= x <= w + margin and -margin <= y <= h + margin

    def to_global(self, point):
        """Monitor pixels to logical desktop coordinates."""
        return (self.monitor.x + point[0], self.monitor.y + point[1])


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])
