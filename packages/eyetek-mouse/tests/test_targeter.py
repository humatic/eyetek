"""The app's targeter: accessibility first, then pixels, in its pixels."""

import numpy as np

from eyetek_mouse.core.screen import Monitor, ScreenMap
from eyetek_mouse.targeter import Targeter

# X11 at 150%: native pixels are 1.5 of the controller's
MAIN = Monitor("A", 0, 0, 1280, 720, scale=1.5, primary=True)
SCREEN = ScreenMap(MAIN, 40, (MAIN,), native_origins=True)


class Finder:
    def __init__(self, found):
        self.found = found
        self.asked = []

    def find(self, center, radius, budget_s):
        self.asked.append((center, radius))
        return self.found


def test_controls_from_the_accessibility_tree_in_these_pixels():
    finder = Finder([((150, 150, 90, 45), "button", "OK")])
    targeter = Targeter(SCREEN, finder)
    (target,) = targeter((100, 100), 50)
    assert finder.asked == [((150, 150), 75)]  # native
    assert target.rect == (100, 100, 60, 30) and target.name == "OK"
    assert targeter.last[0] == "accessibility"


def grabbed_button(rect):
    """A grab of `rect` at 2 image pixels per controller pixel, showing a
    dark button 20 px right of its middle."""
    x, y, w, h = rect
    rgb = np.full((int(h * 2), int(w * 2), 3), 240, np.uint8)
    cx, cy = int(w), int(h)
    rgb[cy - 20 : cy + 20, cx + 40 : cx + 120] = 40
    return rgb, rect


def test_pixels_when_the_tree_has_nothing_near():
    far = Finder([((900, 900, 30, 30), "button", "Far")])
    targeter = Targeter(SCREEN, far, grabbed_button)
    (target,) = targeter((300, 300), 50)
    assert target.source == "pixels"
    x, y, w, h = target.rect
    assert abs(x - 320) <= 1.5 and abs(w - 40) <= 1.5 and abs(h - 20) <= 1.5
    assert targeter.last[0] == "pixels"


def test_nothing_to_find():
    def failing(rect):
        raise RuntimeError("no screen")

    class Broken:
        def find(self, *args):
            raise TimeoutError

    assert Targeter(SCREEN)((10, 10), 50) == []
    assert Targeter(SCREEN, Broken(), failing)((10, 10), 50) == []
    assert Targeter(SCREEN, None, lambda rect: None)((10, 10), 50) == []
