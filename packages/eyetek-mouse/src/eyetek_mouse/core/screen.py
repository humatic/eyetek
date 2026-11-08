"""
Where on the screen: Eyetek's positions are in cm from the top-left corner
of the screen tracking was calibrated on; the mouse works in pixels from
that monitor's corner (logical pixels, as Qt and web pages count them,
which calibration used too).

Positions go on past the calibrated monitor's edges, onto the monitors
beside it: there they are as the desktop arranges the monitors, at the
calibrated monitor's density (as if they were the same size). Where Qt
keeps the monitors' origins in native pixels (X11, Windows), and scales
only their sizes, a scaled monitor's logical rect leaves a gap before the
next: the monitors are laid out in native pixels there instead.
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
    """
    Positions (cm) to pixels from the calibrated monitor's corner, on it
    and on the other monitors (`monitors`, all of them; empty for only the
    calibrated one).
    """

    monitor: Monitor  # the calibrated one
    px_per_cm: float
    monitors: tuple = ()
    native_origins: bool = False  # Qt's origins are native pixels

    @property
    def size(self):
        """The calibrated monitor's size."""
        return (self.monitor.width, self.monitor.height)

    def _layout(self, m):
        """A monitor's rect as the desktop lays them out side by side."""
        if self.native_origins:
            return (m.x, m.y, m.width * m.scale, m.height * m.scale)
        return (m.x, m.y, m.width, m.height)

    def areas(self):
        """Each monitor, and its (x, y, width, height) in these pixels."""
        ox, oy, ow, _ = self._layout(self.monitor)
        k = self.monitor.width / ow  # these pixels per layout pixel
        areas = []
        for m in self.monitors or (self.monitor,):
            x, y, w, h = self._layout(m)
            areas.append((m, ((x - ox) * k, (y - oy) * k, w * k, h * k)))
        return areas

    def to_px(self, xy_cm):
        return (xy_cm[0] * self.px_per_cm, xy_cm[1] * self.px_per_cm)

    def mm_to_px(self, mm):
        return mm / 10 * self.px_per_cm

    def px_to_mm(self, px):
        return px / self.px_per_cm * 10

    def clamp(self, point):
        """The point if it's on a monitor, else the nearest one that is."""
        nearest = None
        for _, rect in self.areas():
            on = _clamp_to(rect, point)
            if on == point:
                return on
            d = distance(on, point)
            if nearest is None or d < nearest[0]:
                nearest = (d, on)
        return nearest[1]

    def locate(self, point):
        """
        (monitor, x, y): the monitor a point is on (else the nearest), and
        the point in its pixels from its corner.
        """
        x, y = point = self.clamp(point)
        areas = self.areas()
        for monitor, (rx, ry, w, h) in areas:
            if rx <= x <= rx + w - 1 and ry <= y <= ry + h - 1:
                return (monitor, *self._local(point, monitor, (rx, ry, w, h)))
        monitor, rect = areas[0]  # not reached
        return (monitor, *self._local(point, monitor, rect))

    def to_native(self, point):
        """
        A point in the desktop's own coordinates, as its accessibility API
        counts them: native pixels where Qt keeps native origins (X11,
        Windows), else Qt's logical ones (macOS's points).
        """
        monitor, lx, ly = self.locate(point)
        x, y, w, h = self._layout(monitor)
        return (x + lx * w / monitor.width, y + ly * h / monitor.height)

    def from_native(self, point):
        """The other way: a point in the desktop's coordinates to these."""
        nx, ny = point
        layouts = [(m, rect, self._layout(m)) for m, rect in self.areas()]
        for m, rect, (x, y, w, h) in layouts:
            if x <= nx < x + w and y <= ny < y + h:
                break
        else:  # off every monitor: by the nearest's
            m, rect, (x, y, w, h) = min(
                layouts,
                key=lambda e: distance((nx, ny), _clamp_to(e[2], (nx, ny))),
            )
        rx, ry, rw, rh = rect
        return (rx + (nx - x) * rw / w, ry + (ny - y) * rh / h)

    def native_scale(self, point):
        """The desktop's pixels per these, at a point."""
        monitor, _, _ = self.locate(point)
        x, y, w, h = self._layout(monitor)
        for m, rect in self.areas():
            if m == monitor:
                return w / rect[2]
        return 1.0

    def area_at(self, point):
        """The (x, y, width, height) of the monitor a point is on."""
        x, y = self.clamp(point)
        areas = self.areas()
        for _, rect in areas:
            rx, ry, w, h = rect
            if rx <= x <= rx + w - 1 and ry <= y <= ry + h - 1:
                return rect
        return areas[0][1]

    def on_monitor(self, point, monitor):
        """
        (x, y, scale): a point in a monitor's own pixels (it may be off
        it), and its pixels per these.
        """
        for m, rect in self.areas():
            if m == monitor:
                return (
                    *self._local(point, m, rect),
                    m.width / rect[2],
                )
        # Not one of them (e.g. between two layouts): by Qt's origins
        x0, y0 = self.monitor.x - monitor.x, self.monitor.y - monitor.y
        return (point[0] + x0, point[1] + y0, 1.0)

    @staticmethod
    def _local(point, monitor, rect):
        rx, ry, w, h = rect
        return (
            (point[0] - rx) * monitor.width / w,
            (point[1] - ry) * monitor.height / h,
        )


def _clamp_to(rect, point):
    x, y, w, h = rect
    return (
        min(max(point[0], float(x)), x + w - 1.0),
        min(max(point[1], float(y)), y + h - 1.0),
    )


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])
