"""
Dwell clicking's toolbar: a column of click types at the calibrated
monitor's right edge. Dwelling on one (or a click on it) makes the next
dwell click that: left (the usual), double, right, or drag (a dwell
presses, the next drops), or turns dwell clicking off until another is
chosen. Its tiles fill and drain as the menu's do.
"""

from .menu import Menu, MenuItem

TOOLBAR_ITEMS = (
    MenuItem("left", "Left", "Click"),
    MenuItem("double", "Double", "Double-click"),
    MenuItem("right", "Right", "Right-click"),
    MenuItem("drag", "Drag", "Press, then drop"),
    MenuItem("off", "Off", "No dwell clicks"),
)
# One-shot kinds: back to a left click after one
ONE_SHOT = ("double", "right", "drag")
GAP_SHARE = 0.12  # between tiles, of a tile's size
MARGIN_SHARE = 0.25  # from the monitor's edge, of a tile's size


class Toolbar(Menu):
    """`tile_px`: each tile's size (square); the kinds' tiles, top down."""

    def __init__(self, size, tile_px, dwell_s):
        self.tile_px = tile_px
        super().__init__(size, TOOLBAR_ITEMS, dwell_s)

    def resize(self, size):
        """A column at the right edge, centered top to bottom."""
        w, h = size
        tile = self.tile_px
        gap = tile * GAP_SHARE
        height = len(self.items) * tile + (len(self.items) - 1) * gap
        x = w - tile - tile * MARGIN_SHARE
        top = (h - height) / 2
        self.tiles = {
            item.id: (x, top + i * (tile + gap), tile, tile)
            for i, item in enumerate(self.items)
        }

    @staticmethod
    def fitting(height, share=0.9):
        """The biggest tiles whose column fits `share` of a height."""
        n = len(TOOLBAR_ITEMS)
        return share * height / (n + (n - 1) * GAP_SHARE)

    @property
    def rect(self):
        """The box around every tile."""
        rects = list(self.tiles.values())
        x0 = min(r[0] for r in rects)
        y0 = min(r[1] for r in rects)
        x1 = max(r[0] + r[2] for r in rects)
        y1 = max(r[1] + r[3] for r in rects)
        return (x0, y0, x1 - x0, y1 - y0)
