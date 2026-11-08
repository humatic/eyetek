"""
The zoom's window: what's around a click, grabbed and magnified, where the
user points at what to click. Clicks go through it, so the click it leads
to lands on what it shows; it draws the circle itself.
"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .overlay import show_while_inactive
from .paint import antialiased, color, draw_badge, draw_cursor, draw_dwell

BORDER_PX = 3
HINT_TOP = 10


class ZoomWindow(QWidget):
    def __init__(self):
        super().__init__()
        flags = (
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
        )
        if QGuiApplication.platformName() == "xcb":
            flags |= Qt.X11BypassWindowManagerHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setWindowTitle("Eyetek Mouse zoom")
        show_while_inactive(self)
        self.layout_ = None  # the targeting.ZoomLayout
        self.monitor = None  # the monitor it's on
        self.pixmap = None  # what it magnifies (None: no grab here)
        self.hint = ""
        self._view = self._config = self._screen = None
        self._drawn = None  # what was last drawn: (cursor, mode)

    def show_zoom(self, layout, pixmap, screen):
        """Open over `layout`'s window rect, showing `pixmap`."""
        self.layout_, self.pixmap, self._screen = layout, pixmap, screen
        x, y, size = layout.window
        middle = (x + size / 2, y + size / 2)
        self.monitor, _, _ = screen.locate(middle)
        lx0, ly0, _ = screen.on_monitor((x, y), self.monitor)
        lx1, ly1, _ = screen.on_monitor((x + size, y + size), self.monitor)
        self.setGeometry(
            round(self.monitor.x + lx0),
            round(self.monitor.y + ly0),
            round(lx1 - lx0),
            round(ly1 - ly0),
        )
        self._drawn = None
        self.show()
        self.raise_()

    def show_view(self, view, config, screen):
        self._view, self._config, self._screen = view, config, screen
        cursor = view.cursor and tuple(round(v) for v in view.cursor)
        dwell = view.dwell and round(view.dwell[2], 2)
        drawn = (cursor, view.lost, view.pressed, dwell)
        if drawn != self._drawn:
            self._drawn = drawn
            self.update()

    def _to_window(self, point):
        """The controller's pixels to this window's."""
        lx, ly, _ = self._screen.on_monitor(point, self.monitor)
        return (
            lx - (self.x() - self.monitor.x),
            ly - (self.y() - self.monitor.y),
        )

    def paintEvent(self, event):
        if self.layout_ is None or self._screen is None:
            return
        painter = antialiased(self)
        try:
            whole = QRectF(self.rect())
            if self.pixmap is not None and not self.pixmap.isNull():
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.drawPixmap(
                    whole, self.pixmap, QRectF(self.pixmap.rect())
                )
            else:
                painter.fillRect(whole, QColor(30, 30, 38))
            config = self._config
            accent = color(config.color if config else "#cd33e6", 1.0)
            painter.setPen(QPen(accent, BORDER_PX))
            painter.setBrush(Qt.NoBrush)
            inset = BORDER_PX / 2
            painter.drawRect(whole.adjusted(inset, inset, -inset, -inset))
            view = self._view
            if view is not None and view.cursor is not None and config:
                _, _, scale = self._screen.on_monitor((0, 0), self.monitor)
                radius = self._screen.mm_to_px(config.diameter_mm) / 2
                draw_cursor(
                    painter,
                    self._to_window(view.cursor),
                    radius * scale,
                    config,
                    lost=view.lost,
                    pressed=view.pressed,
                )
                if view.dwell is not None:  # a dwell picking
                    *point, progress = view.dwell
                    center = self._to_window(point)
                    draw_dwell(
                        painter, center, radius * scale, progress, config
                    )
            if self.hint:
                draw_badge(painter, self.width(), self.hint, top=HINT_TOP)
        finally:
            painter.end()
