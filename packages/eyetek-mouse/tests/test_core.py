"""Monitors, settings and the menu."""

import pytest

from eyetek_mouse.core.config import MouseConfig, gesture_label
from eyetek_mouse.core.menu import Menu
from eyetek_mouse.core.screen import (
    FALLBACK_PX_PER_CM,
    Monitor,
    ScreenMap,
    choose_monitor,
    px_per_cm,
)

LEFT = Monitor("DP-1", 0, 0, 1920, 1080, primary=True)
RIGHT = Monitor("HDMI-1", 1920, 0, 1280, 1024, scale=1.5)


def test_choosing_the_calibrated_monitor():
    assert choose_monitor([RIGHT, LEFT]) == (LEFT, True)  # the main one
    assert choose_monitor([LEFT, RIGHT], "HDMI-1") == (RIGHT, True)
    assert choose_monitor([LEFT, RIGHT], "hdmi-1") == (RIGHT, True)
    assert choose_monitor([LEFT, RIGHT], "VGA") == (LEFT, False)
    assert choose_monitor([], "VGA") == (None, False)


def test_pixels_per_cm_from_the_screen_size():
    assert px_per_cm({}, 1920) == FALLBACK_PX_PER_CM
    settings = dict(screen=dict(size_mm=[480, 270]))
    assert px_per_cm(settings, 1920) == 40
    screen = ScreenMap(LEFT, 40)
    assert screen.to_px((2, 3)) == (80, 120)
    assert screen.mm_to_px(25) == 100
    assert screen.clamp((-5, 2000)) == (0, 1079)
    assert screen == ScreenMap(LEFT, 40)  # by value


def test_positions_go_on_onto_the_other_monitors():
    # Calibrated on the right one; the smaller one on its left sits lower
    small = Monitor("HDMI-1", 0, 200, 1280, 1024)
    main = Monitor("DP-1", 1280, 0, 1920, 1080, primary=True)
    screen = ScreenMap(main, 40, (small, main))
    assert screen.size == (1920, 1080)  # the calibrated one's
    assert screen.clamp((100, 100)) == (100, 100)
    assert screen.locate((100, 100)) == (main, 100, 100)
    # Past its left edge: on the other monitor
    assert screen.clamp((-100, 500)) == (-100, 500)
    assert screen.locate((-100, 500)) == (small, 1180, 300)
    # Above the smaller one, off both: the nearest point on one
    assert screen.clamp((-50, 100)) == (0, 100)
    assert screen.clamp((-500, 0)) == (-500, 200)
    assert screen.locate((-500, 0)) == (small, 780, 0)
    # Past every edge
    assert screen.clamp((5000, -50)) == (1919, 0)
    assert screen.clamp((-2000, 5000)) == (-1280, 1223)


def test_scaled_monitors_are_side_by_side_in_native_pixels():
    # X11 or Windows at 150%: Qt keeps the origins native, and scales the
    # sizes, so the logical rects leave a gap
    a = Monitor("A", 0, 0, 1280, 720, scale=1.5, primary=True)
    b = Monitor("B", 1920, 0, 1280, 720, scale=1.5)
    screen = ScreenMap(a, 40, (a, b), native_origins=True)
    assert screen.locate((1300, 300)) == (b, pytest.approx(20), 300)
    assert screen.clamp((1279.5, 10)) == (1279, 10)  # no gap, half a px
    # Elsewhere (macOS, Wayland) the logical rects are the layout
    logical = ScreenMap(a, 40, (a, Monitor("B", 1280, 0, 1280, 720)))
    assert logical.locate((1300, 300))[1:] == (20, 300)

    # The calibrated one at 100%, a 4K one at 200% beside it: as many
    # pixels again, each B pixel two of the calibrated one's
    a = Monitor("A", 0, 0, 1920, 1080, primary=True)
    b = Monitor("B", 1920, 0, 1920, 1080, scale=2)
    screen = ScreenMap(a, 40, (a, b), native_origins=True)
    assert screen.locate((2020, 100)) == (b, 50, 50)
    assert screen.clamp((5000, 5000)) == (5000, 2159)
    assert screen.clamp((9000, 5000)) == (5759, 2159)
    assert screen.on_monitor((2020, 100), b) == (50, 50, 0.5)
    # Calibrated on the scaled one: its own pixels are these
    screen = ScreenMap(b, 40, (a, b), native_origins=True)
    assert screen.locate((100, 100)) == (b, 100, 100)
    assert screen.locate((-100, 100)) == (a, 1720, 200)


def test_the_desktops_own_coordinates():
    # X11 at 150% beside one at 100%: native pixels
    a = Monitor("A", 0, 0, 1280, 720, scale=1.5, primary=True)
    b = Monitor("B", 1920, 0, 1920, 1080)
    screen = ScreenMap(a, 40, (a, b), native_origins=True)
    assert screen.to_native((100, 100)) == (150, 150)
    assert screen.to_native((1300, 100)) == (1950, 150)
    assert screen.native_scale((100, 100)) == 1.5
    assert screen.native_scale((1300, 100)) == 1.5  # B's, per A's pixels
    for point in [(0, 0), (100, 100), (1300, 100), (2559, 719)]:
        assert screen.from_native(screen.to_native(point)) == point
    assert screen.from_native((-50, 150)) == (-50 / 1.5, 100)  # off both
    # macOS: points, Qt's own
    mac = ScreenMap(a, 40, (a,))
    assert mac.to_native((100, 100)) == (100, 100)
    assert mac.area_at((5000, 10)) == (0, 0, 1280, 720)


def test_config_from_the_servers_settings():
    assert MouseConfig.from_settings({}) == MouseConfig()  # an older server
    settings = dict(
        mouse=dict(
            bindings=dict(
                left_click="SMILE", double_click=None, pause="BLINK_BOTH"
            ),
            cursor=dict(diameter_mm=30, opacity=0.5, color="#112233"),
            follow="click",
            targeting=dict(mode="exact", zoom="never", magnification=2),
            monitor="HDMI-1",
            lost_after_ms=2000,
        )
    )
    config = MouseConfig.from_settings(settings)
    assert config.bindings["left_click"] == "SMILE"
    assert config.bindings["double_click"] is None
    assert config.bindings["right_click"] == "BLINK_EITHER"  # default
    assert (config.diameter_mm, config.opacity, config.color) == (
        30,
        0.5,
        "#112233",
    )
    assert config.crosshair is True
    assert (config.follow, config.targeting, config.monitor) == (
        "click",
        "exact",
        "HDMI-1",
    )
    assert config.action_for("SMILE") == "left_click"
    assert config.action_for("BLINK_BOTH") == "pause"
    assert config.action_for("PUCKER") is None
    assert gesture_label("BLINK_EITHER") == "Blink either"


def test_menu_dwell():
    menu = Menu((1000, 800))
    assert set(menu.tiles) == {"resume", "settings", "recalibrate", "quit"}
    x, y, w, h = menu.tiles["settings"]
    inside = (x + w / 2, y + h / 2)
    assert menu.item_at(inside) == "settings"
    assert menu.item_at((5, 5)) is None
    assert menu.update(inside, 0.0) is None
    assert menu.update(inside, 1.0) is None
    assert menu.progress["settings"] == pytest.approx(1 / 1.5)
    # Looking away drains it, twice as fast
    menu.update((5, 5), 1.25)
    assert menu.progress["settings"] == pytest.approx(1 / 1.5 - 0.5 / 1.5)
    assert menu.update(inside, 2.0) is None  # 1/3 + 0.75 / 1.5
    assert menu.update(inside, 2.3) == "settings"
    assert menu.progress["settings"] == 0  # reset once chosen


def test_the_toolbar_is_a_column_at_the_right_edge():
    from eyetek_mouse.core.toolbar import Toolbar

    toolbar = Toolbar((1000, 800), 100, 0.8)
    ids = [item.id for item in toolbar.items]
    assert ids == ["left", "double", "right", "drag", "off"]
    xs = {round(r[0]) for r in toolbar.tiles.values()}
    assert xs == {875}  # one column, a quarter tile from the edge
    x, y, w, h = toolbar.rect
    assert x + w < 1000 and abs((y + h / 2) - 400) < 1  # centered
    tops = [toolbar.tiles[i][1] for i in ids]
    assert tops == sorted(tops)
    assert toolbar.item_at((925, toolbar.tiles["right"][1] + 50)) == "right"
    assert toolbar.item_at((500, 400)) is None


def test_dwell_settings_from_the_server():
    mouse = dict(dwell=dict(enabled=True, time_ms=1200, toolbar=False))
    config = MouseConfig.from_settings(dict(mouse=mouse))
    assert (config.dwell, config.dwell_ms, config.dwell_toolbar) == (
        True,
        1200,
        False,
    )
    # An Eyetek from before dwell clicking: off
    assert (
        MouseConfig.from_settings(dict(mouse=dict(follow="click"))).dwell
        is False
    )


def test_the_toolbar_fits_a_short_monitor():
    from eyetek_mouse.core.controller import Controller
    from eyetek_mouse.core.screen import Monitor

    short = ScreenMap(Monitor("Small", 0, 0, 800, 400), 40)
    c = Controller(short, MouseConfig(dwell=True, diameter_mm=50))
    _, y, _, h = c.view(0).toolbar.rect
    assert y >= 0 and y + h <= 400
