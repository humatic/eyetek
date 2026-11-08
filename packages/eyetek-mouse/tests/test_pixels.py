"""Controls found in the screen's pixels: drawn shapes and real widgets."""

import numpy as np
import pytest

from eyetek_mouse.core.pixels import components, find_shapes


def canvas(width=200, height=200, shade=245):
    return np.full((height, width, 3), shade, np.uint8)


def fill(image, x, y, w, h, shade):
    image[y : y + h, x : x + w] = shade


def outline(image, x, y, w, h, shade):
    image[y, x : x + w] = shade
    image[y + h - 1, x : x + w] = shade
    image[y : y + h, x] = shade
    image[y : y + h, x + w - 1] = shade


def near(box, expected, slack=2):
    return all(abs(a - b) <= slack for a, b in zip(box, expected))


def test_components_are_the_connected_parts():
    mask = np.zeros((6, 8), bool)
    mask[1:3, 1:3] = True
    mask[4, 5:8] = True
    mask[0:5, 6] = True  # joins the bar below it
    assert sorted(components(mask)) == [(1, 1, 2, 2), (5, 0, 3, 5)]
    assert components(np.zeros((3, 3), bool)) == []


def test_a_bordered_button_and_its_label():
    image = canvas()
    outline(image, 40, 80, 70, 26, 120)  # the button
    for x in range(55, 95, 6):  # its label: letters, closed into a word
        fill(image, x, 88, 4, 10, 30)
    shapes = find_shapes(image, 6, 150)
    assert any(near(s, (39, 79, 72, 28)) for s in shapes)  # the border
    assert any(near(s, (54, 87, 42, 12)) for s in shapes)  # the word


def test_a_flat_filled_button():
    image = canvas()
    fill(image, 120, 30, 50, 22, 70)
    (shape,) = find_shapes(image, 6, 150)
    assert near(shape, (119, 29, 52, 24))


def test_too_small_too_big_and_cut_off_shapes_are_left_out():
    image = canvas()
    fill(image, 10, 10, 2, 2, 0)  # a speck
    fill(image, 30, 30, 160, 160, 0)  # a panel
    fill(image, 0, 100, 20, 20, 0)  # cut by the edge
    assert find_shapes(image, 6, 120) == []


def test_faint_texture_isnt_an_edge():
    rng = np.random.default_rng(0)
    image = (canvas() + rng.integers(-4, 5, (200, 200, 3))).astype(np.uint8)
    assert find_shapes(image, 6, 150) == []
    fill(image, 60, 60, 40, 20, 90)
    assert len(find_shapes(image, 6, 150)) == 1


@pytest.fixture(scope="module")
def qt():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_real_buttons_rendered_by_qt(qt):
    from PySide6.QtWidgets import QPushButton, QWidget

    from eyetek_mouse.ui.capture import image_to_rgb

    window = QWidget()
    window.resize(300, 120)
    buttons = []
    for i, label in enumerate(("OK", "Cancel")):
        b = QPushButton(label, window)
        b.setGeometry(20 + i * 130, 40, 110, 32)
        buttons.append(b)
    rgb = image_to_rgb(window.grab().toImage())
    shapes = find_shapes(rgb, 6, 200)
    for b in buttons:
        g = b.geometry()
        rect = (g.x(), g.y(), g.width(), g.height())
        # The button, or its face within its frame
        assert any(
            s[0] >= rect[0] - 3
            and s[1] >= rect[1] - 3
            and s[0] + s[2] <= rect[0] + rect[2] + 3
            and s[1] + s[3] <= rect[1] + rect[3] + 3
            and s[2] >= rect[2] * 0.6
            for s in shapes
        ), (rect, shapes)
