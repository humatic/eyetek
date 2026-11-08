"""
Where a click lands: the likeliest control near where the user pointed.

Finders list the controls around the click's anchor as Targets: the
system's accessibility tree (buttons, links, fields...), else the screen's
pixels (compact shapes). resolve() picks the one the user most likely
meant, or says it's unsure, for the zoom to let the user pick.

The rules, in short:

- A control the anchor is in is the one (the smallest, when they nest):
  the click lands where the user pointed, kept a little inside its edges.
- Else the circle reaches some: the nearest, at its point nearest the
  anchor (a little inside). Two about as near: unsure. So is any, when
  the finder ran out of time before it had looked all around.
- None: the anchor itself.

Shapes from pixels nest: a button's frame holds its label (one control),
and a panel's holds its buttons (no control itself).

Coordinates are the controller's pixels (see screen.ScreenMap).
"""

import math

from dataclasses import dataclass, field


# Two controls whose distances from the anchor differ by less than this
# share of the circle's radius are about as near: unsure
TIE_SHARE = 0.35
# A click is kept this share of the radius inside a control's edges (at
# most half the control), as a control's edge is easy to miss
INSET_SHARE = 0.15
MIN_INSET_PX = 2.0
# The zoom shows a square this many radii across, around the anchor, and
# at least this many (all the circle reaches), magnified less to fit
ZOOM_SPAN_RADII = 3.0
ZOOM_MIN_SPAN_RADII = 2.2
ZOOM_MARGIN_PX = 16  # kept clear of the monitor's edges


@dataclass(frozen=True)
class Target:
    """A control: its rect (x, y, width, height), what it is, who said."""

    rect: tuple
    kind: str = "control"  # e.g. "button", "link", "text", "shape"
    source: str = "accessibility"  # or "pixels"
    name: str = ""

    @property
    def area(self):
        return self.rect[2] * self.rect[3]

    def contains(self, point):
        x, y, w, h = self.rect
        return x <= point[0] < x + w and y <= point[1] < y + h

    def holds(self, other):
        """Whether another target's rect lies within this one's."""
        x, y, w, h = self.rect
        ox, oy, ow, oh = other.rect
        return (
            other is not self
            and x <= ox
            and y <= oy
            and ox + ow <= x + w
            and oy + oh <= y + h
            and (ow, oh) != (w, h)
        )

    def distance(self, point):
        """From a point to the rect (0 inside)."""
        x, y, w, h = self.rect
        dx = max(x - point[0], 0.0, point[0] - (x + w))
        dy = max(y - point[1], 0.0, point[1] - (y + h))
        return math.hypot(dx, dy)

    def click_point(self, point, inset):
        """The point of the rect nearest `point`, `inset` px inside."""
        x, y, w, h = self.rect
        ix, iy = min(inset, w / 2), min(inset, h / 2)
        return (
            min(max(point[0], x + ix), x + w - ix),
            min(max(point[1], y + iy), y + h - iy),
        )


@dataclass(frozen=True)
class Decision:
    """Where to click, on what (None: on the anchor), and how sure."""

    point: tuple
    target: Target | None = None
    unsure: bool = False
    candidates: tuple = field(default=(), compare=False)


def resolve(anchor, radius, targets, complete=True):
    """
    The Decision for a click anchored at `anchor`, with a circle of
    `radius` px, among `targets` (a finder's; `complete`: whether it
    looked all around the circle).
    """
    reached = _controls([t for t in targets if t.distance(anchor) <= radius])
    if not reached:
        return Decision(anchor, None, candidates=tuple(targets))
    inset = max(MIN_INSET_PX, INSET_SHARE * radius)
    containing = [t for t in reached if t.contains(anchor)]
    if containing:
        target = min(containing, key=lambda t: t.area)
        return Decision(
            target.click_point(anchor, inset),
            target,
            candidates=tuple(reached),
        )
    ranked = sorted(reached, key=lambda t: (t.distance(anchor), t.area))
    target = ranked[0]
    unsure = not complete or (
        len(ranked) > 1
        and ranked[1].distance(anchor) - target.distance(anchor)
        < TIE_SHARE * radius
    )
    return Decision(
        target.click_point(anchor, inset),
        target,
        unsure=unsure,
        candidates=tuple(reached),
    )


def _controls(targets):
    """
    Without the shapes that aren't controls of their own: the one shape
    another holds alone (a button's label), and the shapes that hold
    several (a panel). The accessibility tree's nest as they are (a check
    box in a list's row is a control of its own).
    """
    shapes = [t for t in targets if t.source == "pixels"]
    dropped = set()
    for shape in shapes:
        inner = [s for s in shapes if shape.holds(s)]
        if len(inner) == 1:
            dropped.add(id(inner[0]))
        elif len(inner) > 1:
            dropped.add(id(shape))
    return [t for t in targets if id(t) not in dropped]


@dataclass(frozen=True)
class ZoomLayout:
    """
    The zoom: `source` (x, y, size) is the square it magnifies, shown in
    `window` (x, y, size), both in the controller's pixels.
    """

    source: tuple
    window: tuple

    @property
    def magnification(self):
        return self.window[2] / self.source[2]

    def contains(self, point):
        x, y, size = self.window
        return x <= point[0] < x + size and y <= point[1] < y + size

    def to_source(self, point):
        """A point on the window to the point it shows."""
        sx, sy, ssize = self.source
        wx, wy, _ = self.window
        m = self.magnification
        return (sx + (point[0] - wx) / m, sy + (point[1] - wy) / m)

    def to_window(self, point):
        sx, sy, _ = self.source
        wx, wy, _ = self.window
        m = self.magnification
        return (wx + (point[0] - sx) * m, wy + (point[1] - sy) * m)


def zoom_layout(anchor, radius, magnification, area):
    """
    The zoom around `anchor` on a monitor `area` (x, y, width, height):
    ZOOM_SPAN_RADII radii across, or fewer to keep the magnification asked
    on the monitor, but never fewer than ZOOM_MIN_SPAN_RADII: then it's
    magnified less. Centered on the anchor where it fits.
    """
    ax, ay, aw, ah = area
    room = max(1.0, min(aw, ah) - 2 * ZOOM_MARGIN_PX)
    reach = max(8.0, ZOOM_MIN_SPAN_RADII * radius)
    span = max(reach, min(ZOOM_SPAN_RADII * radius, room / magnification))
    span = min(span, room)
    size = min(span * magnification, room)
    sx = min(max(anchor[0] - span / 2, ax), ax + aw - span)
    sy = min(max(anchor[1] - span / 2, ay), ay + ah - span)
    margin = ZOOM_MARGIN_PX
    wx = min(max(anchor[0] - size / 2, ax + margin), ax + aw - margin - size)
    wy = min(max(anchor[1] - size / 2, ay + margin), ay + ah - margin - size)
    return ZoomLayout((sx, sy, span), (wx, wy, size))
