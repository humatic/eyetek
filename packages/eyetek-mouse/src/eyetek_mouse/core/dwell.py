"""
Dwell clicking: a click where the circle stays still a moment.

The circle counts as still while it stays within a small radius of the
middle of where it's been since it settled (so that it can ease in without
starting over), and not too far from where it was halfway through (a slow,
steady creep isn't still). Held there long enough, the dwell completes,
where the circle was in its second half (in the first, it may still be
easing in).

One click per look: after a click (or a gesture's, or a choice on the
toolbar), the next needs the circle to have moved at least its own width
away. The first too, after a pause: it needs the circle to have moved.
"""

from statistics import median

from .screen import distance

# How far the circle may creep from where it was halfway through, in radii
CREEP_RADII = 1.0
# How far it moves, from where it last clicked, to click again, in radii
REARM_RADII = 2.0


class Dwell:
    def __init__(self):
        self.anchor = None  # the middle of where the circle's been since
        self.origin = None  # the middle, halfway through
        self.since = None  # when it settled
        self.armed = False  # whether this stillness may click
        self._done_at = None  # where the last click was (None: none since)
        self._sum = (0.0, 0.0, 0)  # the positions since, for their middle
        self._points = []  # (when, x, y) since

    def reset(self):
        """Start over (e.g. paused): a click needs the circle to move."""
        self.anchor = self.since = self.origin = self._done_at = None
        self.armed = False

    def disarm(self):
        """
        No click from this stillness (e.g. a gesture just clicked here):
        the next needs the circle to move its own width away.
        """
        self.armed = False
        if self.anchor is not None:
            self._done_at = self.anchor

    def update(self, cursor, now, radius, time_s):
        """
        The circle at `cursor` (None: lost): returns where to click when a
        dwell completes, else None. `radius`: how far it may wander and
        still be still; `time_s`: how long it stays still.
        """
        if cursor is None:
            self.anchor = self.since = self.origin = None
            return None
        done_at = self._done_at
        if done_at is not None and distance(cursor, done_at) > (
            REARM_RADII * radius
        ):
            self._done_at = done_at = None  # far enough: a new look
            self.armed = True
            self._settle(cursor, now)
        if (
            self.anchor is None
            or distance(cursor, self.anchor) > radius
            or distance(cursor, self.origin) > CREEP_RADII * radius
        ):
            # It moved: a new stillness may start here, and click (unless
            # it's still near the last click)
            if self.anchor is not None and done_at is None:
                self.armed = True
            self._settle(cursor, now)
        sx, sy, n = self._sum
        sx, sy, n = sx + cursor[0], sy + cursor[1], n + 1
        self._sum = (sx, sy, n)
        self.anchor = (sx / n, sy / n)
        if now - self.since < time_s / 2:
            self.origin = self.anchor
        if self.armed:
            self._points.append((now, *cursor))
        if self.armed and now - self.since >= time_s:
            half = [p for p in self._points if p[0] >= self.since + time_s / 2]
            point = (median(p[1] for p in half), median(p[2] for p in half))
            self.armed, self._points = False, []
            self._done_at = point
            return point
        return None

    def _settle(self, cursor, now):
        """A new stillness starts here."""
        self.since, self.origin, self.anchor = now, cursor, cursor
        self._sum, self._points = (0.0, 0.0, 0), []

    def progress(self, now, time_s):
        """How far the dwell has gone (0..1), or None when it can't click."""
        if not self.armed or self.since is None:
            return None
        return min(1.0, (now - self.since) / time_s)
