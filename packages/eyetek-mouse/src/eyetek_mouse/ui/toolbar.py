"""
Dwell clicking's toolbar window: the click types in a column at the
calibrated monitor's edge (see core.toolbar). The one chosen is outlined,
and a tile fills as the circle dwells on it; a real click, or a gesture's,
chooses one too. It never takes the keyboard's focus.
"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPen, QRegion
from PySide6.QtWidgets import QWidget

from .overlay import show_while_inactive
from .paint import antialiased, color

CORNER_SHARE = 0.18  # a tile's rounded corners, of its size


class ToolbarWindow(QWidget):
    def __init__(self, on_choose):
        super().__init__()
        flags = (
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        if QGuiApplication.platformName() == "xcb":
            flags |= Qt.X11BypassWindowManagerHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Eyetek Mouse toolbar")
        show_while_inactive(self)
        self._on_choose = on_choose
        self._toolbar = None
        self._origin = (0.0, 0.0)  # its corner, in the controller's pixels
        self._kind = None
        self._accent = "#cd33e6"
        self._drawn = None

    def place(self, toolbar, monitor):
        """Over `toolbar`'s tiles, on the calibrated `monitor`."""
        x, y, w, h = toolbar.rect
        self._toolbar, self._origin = toolbar, (x, y)
        geometry = (
            round(monitor.x + x),
            round(monitor.y + y),
            round(w),
            round(h),
        )
        if self.geometry().getRect() != geometry:
            self.setGeometry(*geometry)
            # Only the tiles take clicks: between them, the windows below
            region = QRegion()
            for _, rect in self._tiles():
                region = region.united(QRegion(rect.toAlignedRect()))
            self.setMask(region)

    def show_view(self, view, config):
        self._kind, self._accent = view.dwell_kind, config.color
        toolbar = view.toolbar
        drawn = (
            self._kind,
            self._accent,
            tuple(round(p, 2) for p in toolbar.progress.values()),
        )
        if drawn != self._drawn:
            self._drawn = drawn
            self.update()

    def _tiles(self):
        ox, oy = self._origin
        for item in self._toolbar.items:
            x, y, w, h = self._toolbar.tiles[item.id]
            yield item, QRectF(x - ox, y - oy, w, h)

    def mousePressEvent(self, event):
        if self._toolbar is None:
            return
        point = event.position()
        for item, rect in self._tiles():
            if rect.contains(point):
                self._on_choose(item.id)
                return

    def paintEvent(self, event):
        if self._toolbar is None:
            return
        painter = antialiased(self)
        try:
            font = QFont()
            font.setPointSize(13)
            font.setWeight(QFont.DemiBold)
            painter.setFont(font)
            for item, rect in self._tiles():
                corner = rect.width() * CORNER_SHARE
                chosen = item.id == self._kind
                painter.setPen(
                    QPen(color(self._accent, 1.0 if chosen else 0.5), 3)
                )
                painter.setBrush(QColor(24, 24, 32, 215))
                painter.drawRoundedRect(
                    rect.adjusted(2, 2, -2, -2), corner, corner
                )
                progress = self._toolbar.progress.get(item.id, 0.0)
                if progress > 0:
                    fill = rect.adjusted(4, 4, -4, -4)
                    fill.setTop(fill.bottom() - fill.height() * progress)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(color(self._accent, 0.45))
                    painter.drawRoundedRect(fill, corner * 0.8, corner * 0.8)
                painter.setPen(
                    QColor(255, 255, 255) if chosen else QColor(220, 220, 228)
                )
                painter.drawText(rect, Qt.AlignCenter, item.label)
        finally:
            painter.end()
