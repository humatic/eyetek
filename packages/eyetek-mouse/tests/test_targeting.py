"""Where a click lands among controls, and the zoom's geometry."""

import pytest

from eyetek_mouse.core.targeting import (
    ZOOM_MARGIN_PX,
    Target,
    resolve,
    zoom_layout,
)

RADIUS = 50
INSET = 7.5  # INSET_SHARE of the radius


def button(x, y, w=60, h=24, name=""):
    return Target((x, y, w, h), "button", name=name)


def test_no_control_in_reach_clicks_the_anchor():
    far = button(300, 300)
    decision = resolve((100, 100), RADIUS, [far])
    assert decision.point == (100, 100) and decision.target is None
    assert not decision.unsure
    assert resolve((100, 100), RADIUS, []).point == (100, 100)


def test_on_a_control_the_click_stays_where_pointed():
    ok = button(80, 90, 60, 24)
    decision = resolve((100, 100), RADIUS, [ok])
    assert decision.target == ok and decision.point == (100, 100)
    assert not decision.unsure
    # Near its edge: kept a little inside
    assert resolve((81, 90.5), RADIUS, [ok]).point == (80 + INSET, 90 + INSET)


def test_nested_controls_the_smallest():
    row = Target((0, 80, 800, 40), "list item")
    check = Target((10, 90, 20, 20), "check box")
    decision = resolve((15, 95), RADIUS, [row, check])
    assert decision.target == check and not decision.unsure
    # The row, beside the check box
    assert resolve((400, 100), RADIUS, [row, check]).target == row


def test_near_one_control_snaps_onto_it():
    ok = button(120, 90)  # 20 px right of the anchor
    decision = resolve((100, 100), RADIUS, [ok])
    assert decision.target == ok and not decision.unsure
    assert decision.point == (120 + INSET, 100)


def test_two_about_as_near_is_unsure():
    left = button(30, 90, 50, 24)  # 20 px away
    right = button(130, 90, 50, 24)  # 30 px away
    decision = resolve((100, 100), RADIUS, [left, right])
    assert decision.unsure and decision.target == left
    assert set(decision.candidates) == {left, right}
    # One much nearer: sure
    right = button(145, 90, 50, 24)  # 45 px
    decision = resolve((100, 100), RADIUS, [left, right])
    assert decision.target == left and not decision.unsure
    # Pointing into one is sure, however near the others
    decision = resolve((79, 100), RADIUS, [left, button(81, 90, 50, 24)])
    assert decision.target == left and not decision.unsure


def test_tiny_controls_are_clicked_at_their_middle():
    dot = Target((100, 100, 6, 6), "radio button")
    assert resolve((90, 90), RADIUS, [dot]).point == (103, 103)


def test_the_zoom_magnifies_around_the_anchor():
    area = (0, 0, 1920, 1080)
    layout = zoom_layout((960, 540), RADIUS, 3, area)
    sx, sy, span = layout.source
    wx, wy, size = layout.window
    assert span == 150 and size == 450 and layout.magnification == 3
    assert (sx + span / 2, sy + span / 2) == (960, 540)
    assert (wx + size / 2, wy + size / 2) == (960, 540)
    # The anchor shows where it is; a point beside it, 3 times as far
    assert layout.to_window((960, 540)) == (960, 540)
    assert layout.to_window((970, 540)) == (990, 540)
    assert layout.to_source((990, 540)) == (970, 540)
    assert layout.contains((960, 540)) and not layout.contains((1200, 540))


def test_the_zoom_stays_on_the_monitor():
    area = (1920, 0, 1280, 1024)  # the monitor to the right
    layout = zoom_layout((1925, 1020), RADIUS, 4, area)
    sx, sy, span = layout.source
    wx, wy, size = layout.window
    assert sx >= 1920 and sy + span <= 1024
    assert wx == 1920 + ZOOM_MARGIN_PX
    assert wy + size == 1024 - ZOOM_MARGIN_PX
    # Still where the source is, on the window
    assert layout.to_source(layout.to_window((1925, 1020))) == (
        pytest.approx(1925),
        pytest.approx(1020),
    )
    # Magnified much on a small monitor: all the circle reaches is still
    # in it (the controls that made it unsure), magnified less
    layout = zoom_layout((100, 100), RADIUS, 8, (0, 0, 640, 480))
    assert layout.source[2] >= 2.2 * RADIUS
    assert layout.window[2] == 480 - 2 * ZOOM_MARGIN_PX
    assert 4 < layout.magnification < 8
    # Fewer radii, rather than less magnification, while they fit
    layout = zoom_layout((500, 500), RADIUS, 5, (0, 0, 1000, 1000))
    assert layout.magnification == 5 and 2.2 * RADIUS <= layout.source[2]


def shape(x, y, w, h):
    return Target((x, y, w, h), "shape", source="pixels")


def test_a_button_and_its_label_are_one_control():
    # From pixels: the frame, and the word inside it
    frame, label = shape(90, 50, 110, 32), shape(125, 60, 39, 12)
    decision = resolve((145, 40), RADIUS, [frame, label])  # just above
    assert decision.target == frame and not decision.unsure
    # Two buttons in a panel's frame: the buttons, and between them unsure
    panel = shape(10, 10, 260, 60)
    ok, cancel = shape(20, 20, 100, 40), shape(160, 20, 100, 40)
    decision = resolve((140, 75), RADIUS, [panel, ok, cancel])
    assert decision.unsure and decision.target in (ok, cancel)
    # The accessibility tree's nest as they are: a check box in a row
    row = Target((0, 80, 800, 40), "list item")
    check = Target((10, 90, 20, 20), "check box")
    assert resolve((15, 75), RADIUS, [row, check]).target == row


def test_a_finder_cut_short_is_unsure_beside_a_control():
    ok = button(120, 90)
    assert resolve((100, 100), RADIUS, [ok], complete=False).unsure
    # On it: sure, whatever else there may be
    assert not resolve((130, 100), RADIUS, [ok], complete=False).unsure


def test_a_slow_creep_clicks_again_only_a_circle_away():
    import math

    from eyetek_mouse.core.dwell import Dwell

    dwell, clicks = Dwell(), []
    dwell.update((0, 0), 0.0, 20, 0.8)
    for i in range(1, 400):  # 30 px/s for 6.6 s, after a move
        t = i / 60
        point = dwell.update((100 + 30 * t, 100), t, 20, 0.8)
        if point:
            clicks.append(point)
    # One where it settled, then one per circle's width (two radii) of creep
    assert 1 <= len(clicks) <= 3
    assert all(math.dist(a, b) > 40 for a, b in zip(clicks, clicks[1:]))
    # Faster: never still
    dwell = Dwell()
    dwell.update((0, 0), 0.0, 20, 0.8)
    assert not any(
        dwell.update((100 + 40 * i / 60, 100), i / 60, 20, 0.8)
        for i in range(1, 400)
    )
