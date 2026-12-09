"""
The menu's window: big tiles over a dimmed monitor, chosen by looking at
one until it fills, with the left-click gesture, or with a real click.
Being the mouse's own window, it works on every desktop. Like the overlay,
it repaints only what changed: the tiles filling, and the circle.
"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPen
from PySide6.QtWidgets import QWidget

from ..core.menu import MENU_ITEMS
from .overlay import show_while_inactive
from .paint import (
    MARGIN_PX,
    antialiased,
    changed_region,
    circle_box,
    color,
    draw_cursor,
    rounded,
)


class MenuWindow(QWidget):
    def __init__(self, on_choose):
        super().__init__()
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        if QGuiApplication.platformName() == "xcb":
            flags |= Qt.X11BypassWindowManagerHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Eyetek Mouse")
        show_while_inactive(self)
        self._on_choose = on_choose
        self.monitor = None
        self._view = None
        self._config = None
        self._screen = None
        self._scene = ()  # what was last asked to be drawn
        self._labels = {item.id: item for item in MENU_ITEMS}
        self.hint = ""

    def place(self, monitor):
        self.monitor = monitor
        self.setGeometry(monitor.x, monitor.y, monitor.width, monitor.height)

    def open(self):
        """
        Show it over its monitor. Under Wayland, where a window can't be
        placed, full screen on that monitor's screen.
        """
        if QGuiApplication.platformName().startswith("wayland"):
            from .capture import qscreen_for

            self.winId()  # its native window, to put on the screen
            qscreen = qscreen_for(self.monitor) if self.monitor else None
            if qscreen is not None:
                self.windowHandle().setScreen(qscreen)
            self.showFullScreen()
        else:
            self.show()
        self.raise_()

    def show_view(self, view, config, screen):
        """Draw `view`, repainting what changed; returns that region."""
        self._view, self._config, self._screen = view, config, screen
        scene = self._describe()
        region = changed_region(self._scene, scene)
        self._scene = scene
        if not region.isEmpty():
            self.update(region)
        return region

    def resizeEvent(self, event):
        self._scene = self._describe()  # all of it is repainted anyway
        super().resizeEvent(event)

    def _describe(self):
        """What paintEvent draws, as (what, box) pairs."""
        view, config, screen = self._view, self._config, self._screen
        menu = view.menu if view else None
        accent = config.color if config else None
        tiles = tuple(menu.tiles.items()) if menu else None
        # The layout: when it changes, everything is repainted
        scene = [
            (("layout", tiles, self.hint, accent, self.size()), self.rect())
        ]
        if menu is None:
            return tuple(scene)
        hovered = menu.item_at(None if view.lost else view.cursor)
        for item_id, (x, y, w, h) in menu.tiles.items():
            progress = round(menu.progress[item_id], 3)
            box = QRectF(x, y, w, h).adjusted(
                -MARGIN_PX, -MARGIN_PX, MARGIN_PX, MARGIN_PX
            )
            scene.append(
                (
                    ("tile", item_id, progress, item_id == hovered),
                    box.toAlignedRect(),
                )
            )
        if view.cursor is not None and config and screen:
            radius = screen.mm_to_px(config.diameter_mm) / 2
            look = (config.opacity, config.crosshair, radius)
            scene.append(
                (
                    ("cursor", rounded(view.cursor), view.lost, look),
                    circle_box(view.cursor, radius),
                )
            )
        return tuple(scene)

    def mousePressEvent(self, event):
        menu = self._view.menu if self._view else None
        if menu is None:
            return
        pos = event.position()
        item = menu.item_at((pos.x(), pos.y()))
        if item:
            self._on_choose(item)

    def paintEvent(self, event):
        view, config, screen = self._view, self._config, self._screen
        menu = view.menu if view else None
        painter = antialiased(self)
        try:
            painter.fillRect(self.rect(), QColor(10, 10, 16, 190))
            if menu is None:
                return
            hovered = menu.item_at(None if view.lost else view.cursor)
            for item_id, (x, y, w, h) in menu.tiles.items():
                self._draw_tile(
                    painter,
                    QRectF(x, y, w, h),
                    self._labels[item_id],
                    menu.progress[item_id],
                    item_id == hovered,
                    config,
                )
            if self.hint:
                painter.setPen(QColor(230, 230, 240))
                font = QFont()
                font.setPointSize(16)
                painter.setFont(font)
                top = min(t[1] for t in menu.tiles.values())
                painter.drawText(
                    QRectF(0, top - 70, self.width(), 50),
                    Qt.AlignCenter,
                    self.hint,
                )
            if view.cursor is not None and config and screen:
                radius = screen.mm_to_px(config.diameter_mm) / 2
                draw_cursor(
                    painter, view.cursor, radius, config, lost=view.lost
                )
        finally:
            painter.end()

    def _draw_tile(self, painter, rect, item, progress, hovered, config):
        accent = config.color if config else "#cd33e6"
        radius = 24
        painter.setPen(QPen(color(accent, 0.9 if hovered else 0.5), 3))
        painter.setBrush(QColor(32, 32, 44, 235))
        painter.drawRoundedRect(rect, radius, radius)
        if progress > 0:
            fill = QRectF(rect)
            fill.setHeight(rect.height() * progress)
            fill.moveBottom(rect.bottom())
            painter.save()
            painter.setClipRect(fill)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color(accent, 0.55))
            painter.drawRoundedRect(rect, radius, radius)
            painter.restore()
        painter.setPen(QColor(255, 255, 255))
        title = QFont()
        title.setPointSize(max(18, int(rect.height() / 7)))
        title.setWeight(QFont.DemiBold)
        painter.setFont(title)
        top = QRectF(rect)
        top.setHeight(rect.height() * 0.6)
        painter.drawText(top, Qt.AlignHCenter | Qt.AlignBottom, item.label)
        hint = QFont()
        hint.setPointSize(max(12, int(rect.height() / 16)))
        painter.setFont(hint)
        painter.setPen(QColor(210, 210, 225))
        bottom = QRectF(rect)
        bottom.setTop(rect.top() + rect.height() * 0.62)
        painter.drawText(bottom, Qt.AlignHCenter | Qt.AlignTop, item.hint)
