"""
The controls around a click's anchor, for the controller's targeting: from
the system's accessibility tree, else from the screen's pixels (see
core.targeting and core.pixels). In the controller's pixels.
"""

import logging
import time

from .core.pixels import find_shapes
from .core.targeting import Target
from .platform.a11y import Found


logger = logging.getLogger(__name__)

# The pixels looked at: this many radii around the anchor, so that a
# control the circle reaches is in them whole (a shape cut by their edge
# can't be told from a panel)
CAPTURE_RADII = 3.0
# Shapes of a control's size (mm): smaller are specks, bigger are panels
SHAPE_MM = (1.5, 40)
FINDER_BUDGET_S = 0.06


class Targeter:
    """
    `finder`: the accessibility finder (None: none here); `grab(rect)`:
    the screen in `rect` (x, y, w, h in the controller's pixels), as (RGB
    array, the rect it shows: `rect`, or the part on one monitor), or
    None.
    """

    def __init__(self, screen, finder=None, grab=None):
        self.screen = screen
        self.finder = finder
        self.grab = grab
        self.last = None  # (source, ms) of the latest answer, for the log

    def __call__(self, anchor, radius):
        """
        A Found list of Targets; `complete` is False when the finder ran out
        of time before it had looked all around.
        """
        start = time.perf_counter()
        targets = self._from_finder(anchor, radius)
        source = "accessibility"
        if not any(t.distance(anchor) <= radius for t in targets):
            targets = Found(self._from_pixels(anchor, radius))
            source = "pixels"
        self.last = (source, (time.perf_counter() - start) * 1000)
        logger.debug(
            "Targets by %s in %.0f ms: %s",
            source,
            self.last[1],
            ", ".join(f"{t.kind} {t.name!r} {t.rect}" for t in targets),
        )
        if not targets.complete:
            logger.debug("The finder ran out of time")
        return targets

    def _from_finder(self, anchor, radius):
        if self.finder is None:
            return Found()
        screen = self.screen
        center = screen.to_native(anchor)
        scale = screen.native_scale(anchor)
        try:
            found = self.finder.find(center, radius * scale, FINDER_BUDGET_S)
        except Exception:
            logger.debug("The accessibility finder failed", exc_info=True)
            return Found()
        targets = (
            Found() if getattr(found, "complete", True) else Found.partial()
        )
        for (x, y, w, h), kind, name in found:
            x0, y0 = screen.from_native((x, y))
            x1, y1 = screen.from_native((x + w, y + h))
            targets.append(Target((x0, y0, x1 - x0, y1 - y0), kind, name=name))
        return targets

    def _from_pixels(self, anchor, radius):
        if self.grab is None:
            return []
        half = CAPTURE_RADII * radius
        try:
            grabbed = self.grab(
                (anchor[0] - half, anchor[1] - half, 2 * half, 2 * half)
            )
        except Exception:
            logger.debug("Can't grab the screen", exc_info=True)
            return []
        if grabbed is None or not grabbed[0].size:
            return []
        rgb, (x, y, w, _) = grabbed
        scale = rgb.shape[1] / w
        lo, hi = (self.screen.mm_to_px(mm) * scale for mm in SHAPE_MM)
        return [
            Target(
                (
                    float(x + sx / scale),
                    float(y + sy / scale),
                    float(sw / scale),
                    float(sh / scale),
                ),
                "shape",
                source="pixels",
            )
            for sx, sy, sw, sh in find_shapes(rgb, lo, hi)
        ]
