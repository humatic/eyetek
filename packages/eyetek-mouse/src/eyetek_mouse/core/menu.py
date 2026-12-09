"""
The mouse's menu: four big tiles, chosen by looking at one until it fills
(dwell), or with the left-click gesture. Opened by holding the pause
gesture, so that the mouse's own settings stay within reach hands-free.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class MenuItem:
    id: str
    label: str
    hint: str


MENU_ITEMS = (
    MenuItem("resume", "Resume", "Back to moving and clicking"),
    MenuItem("settings", "Settings", "The mouse's settings, in Eyetek"),
    MenuItem("recalibrate", "Calibrate", "Calibrate tracking again"),
    MenuItem("quit", "Quit", "Close Eyetek Mouse"),
)

DWELL_S = 1.5  # looking at a tile this long chooses it
DRAIN_RATE = 2  # the fill drains this much faster when looking away
GAP = 0.04  # between tiles, as a fraction of the menu's area
AREA = 0.7  # the tiles cover this much of the monitor, each way


class Menu:
    """Which tile the cursor is on, and how far its dwell has filled."""

    def __init__(self, size, items=MENU_ITEMS, dwell_s=DWELL_S):
        self.items = items
        self.dwell_s = dwell_s
        self.progress = {item.id: 0.0 for item in items}
        self.resize(size)
        self._last = None

    def resize(self, size):
        """Lay the tiles out, two by two, centered on a monitor of `size`."""
        w, h = size
        cols = 2
        rows = (len(self.items) + cols - 1) // cols
        area_w, area_h = w * AREA, h * AREA
        gap = min(area_w, area_h) * GAP
        tile_w = (area_w - gap * (cols - 1)) / cols
        tile_h = (area_h - gap * (rows - 1)) / rows
        left, top = (w - area_w) / 2, (h - area_h) / 2
        self.tiles = {}
        for i, item in enumerate(self.items):
            r, c = divmod(i, cols)
            x = left + c * (tile_w + gap)
            y = top + r * (tile_h + gap)
            self.tiles[item.id] = (x, y, tile_w, tile_h)

    def item_at(self, point):
        if point is None:
            return None
        x, y = point
        for item_id, (tx, ty, tw, th) in self.tiles.items():
            if tx <= x <= tx + tw and ty <= y <= ty + th:
                return item_id
        return None

    def update(self, point, now):
        """
        Fill the tile the cursor is on, drain the others. Returns the id of
        a tile whose dwell completed, if one did.
        """
        dt = 0.0 if self._last is None else max(0.0, now - self._last)
        self._last = now
        hovered = self.item_at(point)
        chosen = None
        for item_id in self.progress:
            p = self.progress[item_id]
            if item_id == hovered:
                p = min(1.0, p + dt / self.dwell_s)
                if p >= 1.0:
                    chosen = item_id
            else:
                p = max(0.0, p - DRAIN_RATE * dt / self.dwell_s)
            self.progress[item_id] = p
        if chosen:
            self.reset()
        return chosen

    def reset(self):
        for item_id in self.progress:
            self.progress[item_id] = 0.0
        self._last = None
