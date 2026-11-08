"""The windows draw every state without errors (offscreen)."""

import pytest

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication

from eyetek_mouse.core.config import MouseConfig
from eyetek_mouse.core.controller import Controller
from eyetek_mouse.core.screen import Monitor, ScreenMap
from eyetek_mouse.ui.menu import MenuWindow
from eyetek_mouse.ui.overlay import Overlay, overlay_supported
from eyetek_mouse.ui.tray import Tray, mouse_icon

MONITOR = Monitor("Main", 0, 0, 800, 600, primary=True)
SCREEN = ScreenMap(MONITOR, 40)


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


def views():
    c = Controller(SCREEN, MouseConfig())
    c.set_connected(True)
    c.set_tracking(True)
    yield c.view(0)  # nothing yet
    c.on_position(1000, (5, 5), 1.0)
    c.tick(1.0)
    yield c.view(1.0)
    c.on_gesture("PUCKER", True, 900, 1.5)
    c.tick(1.5)
    yield c.view(1.5)  # pressed, with a flash
    c.pause()
    yield c.view(1.6)
    c.open_menu()
    yield c.view(1.7)


def test_overlay_and_menu_draw(qt):
    assert overlay_supported() == (False, "no display (Qt platform offscreen)")
    overlay = Overlay()
    overlay.place(MONITOR)
    menu = MenuWindow(lambda item: None)
    menu.place(MONITOR)
    menu.hint = "Look at a tile"
    for view in views():
        for message in (None, "Paused"):
            overlay.show_view(
                view, MouseConfig(crosshair=True), SCREEN, message
            )
            assert not overlay.grab().isNull()
        menu.show_view(view, MouseConfig(), SCREEN)
        assert not menu.grab().isNull()
    assert overlay.size().width() == 800


def test_tray_without_a_system_tray(qt):
    assert not mouse_icon().isNull()
    tray = Tray(lambda: None, lambda: None, lambda: None, lambda: None)
    tray.set_paused(True)
    tray.hide()


def tracking_controller():
    c = Controller(SCREEN, MouseConfig())
    c.set_connected(True)
    c.set_tracking(True)
    c.on_position(1000, (5, 5), 1.0)
    for i in range(30):  # settled
        c.tick(1.0 + i / 60)
    return c


def test_windows_stay_shown_while_the_app_is_inactive(qt):
    # macOS hides tool windows of inactive apps, and the mouse never is
    for window in (Overlay(), MenuWindow(lambda item: None)):
        assert window.testAttribute(Qt.WA_MacAlwaysShowToolWindow)


def test_the_overlay_repaints_only_what_changed(qt):
    overlay = Overlay()
    overlay.place(MONITOR)
    c = tracking_controller()
    config = MouseConfig()
    view = c.view(2.0)
    first = overlay.show_view(view, config, SCREEN)
    assert not first.isEmpty()
    whole = overlay.rect()
    assert first.boundingRect() != whole
    # Nothing moved: nothing to repaint
    assert overlay.show_view(c.view(2.0), config, SCREEN).isEmpty()

    # The circle moved: where it was, and where it is
    old = QPoint(*map(round, view.cursor))
    c.on_position(1100, (6, 5), 2.1)
    for i in range(30):
        c.tick(2.1 + i / 60)
    view = c.view(3.0)
    region = overlay.show_view(view, config, SCREEN)
    new = QPoint(*map(round, view.cursor))
    assert region.contains(old) and region.contains(new)
    radius = SCREEN.mm_to_px(config.diameter_mm) / 2
    assert region.boundingRect().height() < 2 * radius + 20

    # A badge: only it
    region = overlay.show_view(view, config, SCREEN, "Paused")
    assert not region.isEmpty() and not region.contains(new)
    assert region.boundingRect().top() < 60
    assert overlay.show_view(view, config, SCREEN, "Paused").isEmpty()
    assert not overlay.show_view(view, config, SCREEN).isEmpty()


def test_each_overlay_draws_the_circle_when_its_on_its_monitor(qt):
    right = Monitor("Right", 800, 0, 1024, 768)
    screen = ScreenMap(MONITOR, 40, (MONITOR, right))
    c = Controller(screen, MouseConfig())
    c.set_connected(True)
    c.set_tracking(True)
    c.on_position(1000, (25, 5), 1.0)  # (1000, 200): on the right one
    for i in range(30):
        c.tick(1.0 + i / 60)
    view = c.view(2.0)
    overlays = {}
    for monitor in (MONITOR, right):
        overlays[monitor.name] = overlay = Overlay()
        overlay.place(monitor)
    config = MouseConfig()
    assert overlays["Main"].show_view(view, config, screen).isEmpty()
    region = overlays["Right"].show_view(view, config, screen)
    assert region.contains(QPoint(200, 200))  # in its own pixels
    assert not overlays["Right"].grab().isNull()

    # It moves back: the right one repaints where it was, the main one
    # where it is
    c.on_position(1100, (10, 5), 2.1)
    for i in range(30):
        c.tick(2.1 + i / 60)
    view = c.view(3.0)
    assert (
        overlays["Right"]
        .show_view(view, config, screen)
        .contains(QPoint(200, 200))
    )
    assert (
        overlays["Main"]
        .show_view(view, config, screen)
        .contains(QPoint(400, 200))
    )


def test_the_menu_repaints_only_what_changed(qt):
    menu = MenuWindow(lambda item: None)
    menu.place(MONITOR)
    c = tracking_controller()
    c.open_menu()
    config = MouseConfig()
    # Opened: all of it
    assert menu.show_view(c.view(2.0), config, SCREEN).boundingRect() == (
        menu.rect()
    )
    assert menu.show_view(c.view(2.0), config, SCREEN).isEmpty()
    # Looking at a tile fills it: that tile (and the circle)
    tile = c.view(2.0).menu.item_at(c.view(2.0).cursor)
    x, y, w, h = c.view(2.0).menu.tiles[tile]
    c.tick(2.5)
    region = menu.show_view(c.view(2.5), config, SCREEN)
    assert not region.isEmpty() and region.boundingRect() != menu.rect()
    assert region.boundingRect().contains(QRect(x, y, w, h))
