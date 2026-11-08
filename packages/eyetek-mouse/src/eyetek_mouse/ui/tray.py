"""
The tray icon: pause, resume, the menu, the settings and quitting with a
real mouse, e.g. for a helper. Some desktops have no tray (GNOME, without
an extension); the mouse works without it.
"""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .paint import color


def mouse_icon(hex_color="#cd33e6", size=64):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    c = size / 2
    painter.setPen(QPen(color(hex_color), size / 12))
    painter.setBrush(color(hex_color, 0.35))
    painter.drawEllipse(QPointF(c, c), size * 0.4, size * 0.4)
    painter.drawLine(QPointF(c - size / 6, c), QPointF(c + size / 6, c))
    painter.drawLine(QPointF(c, c - size / 6), QPointF(c, c + size / 6))
    painter.end()
    return QIcon(pixmap)


class Tray:
    def __init__(self, on_pause, on_menu, on_settings, on_quit):
        self.icon = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.icon = QSystemTrayIcon(mouse_icon())
        self.icon.setToolTip("Eyetek Mouse")
        menu = QMenu()
        self._pause = QAction("Pause")
        self._pause.triggered.connect(on_pause)
        menu.addAction(self._pause)
        for label, slot in (
            ("Open the menu", on_menu),
            ("Settings", on_settings),
            ("Quit", on_quit),
        ):
            action = QAction(label, menu)
            action.triggered.connect(slot)
            menu.addAction(action)
        self._menu = menu  # kept alive
        self.icon.setContextMenu(menu)
        self.icon.show()

    def set_paused(self, paused):
        if self.icon is not None:
            self._pause.setText("Resume" if paused else "Pause")

    def hide(self):
        if self.icon is not None:
            self.icon.hide()
