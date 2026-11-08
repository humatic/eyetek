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
    assert screen.to_global((10, 20)) == (10, 20)
    assert ScreenMap(RIGHT, 40).to_global((10, 20)) == (1930, 20)
    assert screen == ScreenMap(LEFT, 40)  # by value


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
