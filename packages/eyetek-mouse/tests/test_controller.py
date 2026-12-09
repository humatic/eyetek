"""The controller's rules, driven by synthetic events and a fake clock."""

import pytest

from eyetek_mouse.core.config import MouseConfig
from eyetek_mouse.core.controller import (
    GRACE_S,
    HANDS_OFF_S,
    MENU_HOLD_S,
    SERVER_END_LAG_S,
    GRACE_S as ZOOM_GRACE_S,
    ZOOM_TIMEOUT_S,
    Click,
    CloseMenu,
    CloseZoom,
    Controller,
    Mode,
    Move,
    OpenMenu,
    OpenPage,
    OpenZoom,
    Press,
    Quit,
    Release,
    Scroll,
)
from eyetek_mouse.core.screen import Monitor, ScreenMap
from eyetek_mouse.core.targeting import Target


MONITOR = Monitor("Main", 0, 0, 1000, 800, primary=True)
PX_PER_CM = 40.0  # so the default 25 mm circle is 100 px across
SCREEN = ScreenMap(MONITOR, PX_PER_CM)
FRAME_S = 1 / 30
TICK_S = 1 / 60
# Eyetek reports a gesture's end this long after it stops, at the earliest
END_S = SERVER_END_LAG_S + FRAME_S


class Sim:
    """A controller, fed positions at 30 Hz and ticked at 60 Hz."""

    def __init__(self, targeter=None, **config):
        self.c = Controller(SCREEN, MouseConfig(**config), targeter)
        self.c.set_connected(True)
        self.c.set_tracking(True)
        self.now = 100.0
        self.position = None  # cm; None: no face
        self.joystick = None
        self.intents = []
        self._next_frame = self.now

    @property
    def ms(self):
        return round(self.now * 1000)

    def run(self, seconds):
        end = self.now + seconds
        while self.now < end - 1e-9:
            self.now = min(end, self.now + TICK_S)
            if self.now >= self._next_frame:
                self._next_frame += FRAME_S
                if self.position is not None:
                    self.c.on_position(self.ms, self.position, self.now)
                if self.joystick is not None:
                    self.c.on_joystick(self.ms, self.joystick, self.now)
            self.intents += self.c.tick(self.now)
        return self

    def gesture(self, name, active, delay_ms=150):
        """A gesture event; ACTIVE ones carry the time the gesture began
        plus the moment it took to be reported, as the server's do."""
        self.c.on_gesture(name, active, self.ms - delay_ms, self.now)
        self.intents += self.c.drain()
        return self

    def tap(self, name, held=0.0):
        """A gesture made for `held` seconds, and its end when Eyetek
        would report it."""
        return self.gesture(name, True).run(held + END_S).gesture(name, False)

    def look_at(self, x, y):
        """Positions at (x, y) px."""
        self.position = (x / PX_PER_CM, y / PX_PER_CM)
        return self

    def take(self, *kinds):
        out = [i for i in self.intents if not kinds or isinstance(i, kinds)]
        self.intents = []
        return out


def px(cm):
    return cm * PX_PER_CM


def test_the_pointer_follows_the_circle():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(0.5)
    moves = sim.take(Move)
    assert moves and moves[-1] == Move(
        pytest.approx(400, abs=1), pytest.approx(400, abs=1)
    )

    # Smoothed: a jump is eased into
    sim.position = (12, 10)
    sim.run(FRAME_S)
    assert 400 < sim.take(Move)[-1].x < 480
    sim.run(0.5)
    assert sim.take(Move)[-1].x == pytest.approx(480, abs=1)

    # Still: nothing more to send
    sim.run(0.5)
    assert sim.take(Move) == []


def test_with_follow_click_the_pointer_only_moves_to_click():
    sim = Sim(follow="click")
    sim.position = (10, 10)
    sim.run(1)
    assert sim.take(Move) == []
    sim.gesture("SMILE", True)
    assert sim.take() == [
        Click("left", 2, pytest.approx(400), pytest.approx(400))
    ]


def test_the_anchor_ignores_drift_just_before_the_reported_start():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    # Recognizing the gesture takes a moment: the face drifted before the
    # time the gesture was reported to start
    sim.position = (11, 10.5)
    sim.run(0.25)
    sim.gesture("PUCKER", True, delay_ms=150)
    [press] = sim.take(Press)
    assert (press.x, press.y) == (400, 400)


def test_the_anchor_is_the_median_of_the_positions_before():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.position = (20, 20)  # one stray frame...
    sim.run(FRAME_S)
    sim.position = (10, 10)
    sim.run(0.45 - FRAME_S)  # ...about 300 ms before the reported start
    sim.gesture("PUCKER", True, delay_ms=150)
    [press] = sim.take(Press)
    assert (press.x, press.y) == (400, 400)


def test_the_anchor_without_positions_just_before():
    # A gap in the positions: the last one before it
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.position = None
    sim.run(0.6)
    sim.position = (12, 10)
    sim.run(0.2)
    sim.gesture("PUCKER", True, delay_ms=150)
    [press] = sim.take(Press)
    assert (press.x, press.y) == (400, 400)
    sim.gesture("PUCKER", False)

    # None that early: where the circle is
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("PUCKER", True, delay_ms=1000)
    [press] = sim.take(Press)
    assert (press.x, press.y) == (pytest.approx(400), pytest.approx(400))


def test_a_click_lands_where_the_user_pointed_before_the_gesture():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    # Puckering moves the face: the position drifts while the gesture is
    # being recognized
    sim.position = (11, 10.5)
    sim.run(0.15)
    sim.gesture("PUCKER", True, delay_ms=150)
    [press] = sim.take(Press)
    assert (press.button, press.x, press.y) == ("left", 400, 400)


def test_a_short_gesture_clicks_and_a_long_one_drags():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.take()

    # Short: down and up where it went down, even if the face moved
    sim.gesture("PUCKER", True)
    sim.position = (10.5, 10)
    sim.run(END_S)
    sim.gesture("PUCKER", False)
    assert sim.take() == [Press("left", 400, 400), Release("left")]
    sim.run(0.5)
    assert sim.take(Move)  # then it follows the circle again

    # Long, and moving away: the pointer drags along
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    assert len(sim.take(Press)) == 1
    sim.run(0.5)
    assert sim.take(Move) == []  # not moved away yet
    sim.position = (15, 10)
    sim.run(0.5 + END_S)  # let go after 0.5 s
    sim.gesture("PUCKER", False)
    intents = sim.take()
    moves = [i for i in intents if isinstance(i, Move)]
    assert moves and moves[-1].x > 550
    assert intents[-1] == Release("left")


def test_looking_away_after_a_click_does_not_drag():
    # Eyetek reports the end of even the briefest gesture 0.4 s after it
    # stops: the user is looking at the next thing by then
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    sim.run(0.2)
    sim.position = (12, 10)
    sim.run(0.25)
    sim.gesture("PUCKER", False)
    assert sim.take() == [Press("left", 400, 400), Release("left")]

    # Even after a click held a little longer
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    sim.run(0.45)  # let go...
    sim.position = (13, 10)  # ...and look away
    sim.run(END_S)
    sim.gesture("PUCKER", False)
    assert sim.take() == [Press("left", 400, 400), Release("left")]


def test_a_quick_flick_does_not_drag():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    sim.position = (13, 10)  # 120 px: beyond the circle
    sim.run(0.2 + END_S)  # let go after 0.2 s
    sim.gesture("PUCKER", False)
    assert sim.take() == [Press("left", 400, 400), Release("left")]


def test_right_click_holds_the_right_button():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.tap("BLINK_EITHER")
    assert sim.take(Press, Release) == [
        Press("right", 400, 400),
        Release("right"),
    ]


def test_unbound_gestures_do_nothing():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.tap("SMIRK_LEFT")
    assert sim.take(Press, Release, Click) == []


def test_pausing_and_resuming():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.tap("BROWS_UP")
    assert sim.c.mode == Mode.PAUSED
    sim.take()

    # Paused: no moves, no clicks
    sim.position = (12, 12)
    sim.run(0.5)
    sim.tap("PUCKER")
    assert sim.take(Move, Press, Release) == []

    # Resumed, after a moment's grace
    sim.tap("BROWS_UP")
    assert sim.c.mode == Mode.TRACKING
    sim.gesture("PUCKER", True)
    assert sim.take(Press) == []
    sim.gesture("PUCKER", False)
    sim.run(GRACE_S + TICK_S)
    sim.gesture("PUCKER", True)
    assert len(sim.take(Press)) == 1


def test_pausing_lets_go_of_a_held_button():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("PUCKER", True)
    sim.c.pause()  # e.g. from the tray
    assert sim.c.drain() == [Release("left")]
    sim.gesture("PUCKER", False)
    assert sim.take(Release) == []  # once only


def test_holding_pause_opens_the_menu():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("BROWS_UP", True).run(MENU_HOLD_S + 0.1)
    assert sim.take(OpenMenu) == [OpenMenu()]
    assert sim.c.mode == Mode.MENU
    sim.gesture("BROWS_UP", False)
    assert sim.c.mode == Mode.MENU  # its end doesn't close it

    # Looking at a tile until it fills chooses it: Resume is top left
    menu = sim.c.view(sim.now).menu
    x, y, w, h = menu.tiles["resume"]
    sim.position = ((x + w / 2) / PX_PER_CM, (y + h / 2) / PX_PER_CM)
    sim.run(2.0)
    assert sim.c.mode == Mode.TRACKING
    assert CloseMenu() in sim.take()


def test_in_the_menu_left_click_chooses_and_pause_closes():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.c.open_menu()
    menu = sim.c.view(sim.now).menu
    x, y, w, h = menu.tiles["quit"]
    sim.look_at(x + w / 2, y + h / 2).run(0.6)
    sim.take()
    sim.gesture("PUCKER", True)
    assert sim.take() == [CloseMenu(), Quit()]
    sim.gesture("PUCKER", False)

    sim.c.open_menu()
    sim.tap("BROWS_UP")
    assert sim.c.mode == Mode.PAUSED  # as it was before the menu
    assert CloseMenu() in sim.take()


def test_in_the_menu_left_click_chooses_the_tile_pointed_at():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.c.open_menu()
    menu = sim.c.view(sim.now).menu
    x, y, w, h = menu.tiles["quit"]  # bottom right
    sim.look_at(x + w / 2, y + h / 2).run(0.6)
    # Puckering moves the face, here into the next tile to the left
    x, y, w, h = menu.tiles["recalibrate"]
    sim.look_at(x + w / 2, y + h / 2).run(0.15)
    sim.take()
    sim.gesture("PUCKER", True)
    assert sim.take() == [CloseMenu(), Quit()]


def test_a_held_pause_gesture_opens_or_closes_the_menu_once():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.c.open_menu()  # e.g. from the tray
    sim.gesture("BROWS_UP", True)
    # Resume, chosen by dwell while the brows are still up
    menu = sim.c.view(sim.now).menu
    x, y, w, h = menu.tiles["resume"]
    sim.look_at(x + w / 2, y + h / 2).run(2.0)
    assert sim.c.mode == Mode.TRACKING
    sim.run(MENU_HOLD_S)
    assert sim.take(OpenMenu, CloseMenu) == [OpenMenu(), CloseMenu()]
    sim.gesture("BROWS_UP", False)
    assert sim.c.mode == Mode.TRACKING  # nor does its end pause

    # Held until the menu opens, then a tile chosen: the same
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("BROWS_UP", True).run(MENU_HOLD_S + 0.1)
    assert sim.c.mode == Mode.MENU
    sim.c.choose("settings", sim.now)
    sim.run(MENU_HOLD_S)
    sim.gesture("BROWS_UP", False)
    assert sim.c.mode == Mode.TRACKING
    assert sim.take(OpenMenu, CloseMenu) == [OpenMenu(), CloseMenu()]


def test_the_pause_gesture_is_forgotten_when_its_end_may_not_come():
    def held():
        sim = Sim()
        sim.position = (10, 10)
        sim.run(1)
        sim.gesture("BROWS_UP", True).run(0.3)
        return sim

    def check(sim):
        sim.position = None
        sim.run(MENU_HOLD_S)
        assert sim.take(OpenMenu) == []
        assert sim.c.mode == Mode.TRACKING

    sim = held()
    sim.c.set_connected(False)  # its end went out while disconnected
    check(sim)
    sim = held()
    sim.c.set_tracking(False)
    check(sim)

    # The face lost
    sim = Sim(lost_after_ms=200)
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("BROWS_UP", True)
    check(sim)
    sim.gesture("BROWS_UP", False)
    assert sim.c.mode == Mode.TRACKING

    # The pause gesture bound to another action
    sim = held()
    swapped = dict(
        MouseConfig().bindings, left_click="BROWS_UP", pause="PUCKER"
    )
    sim.c.configure(MouseConfig(bindings=swapped))
    sim.run(MENU_HOLD_S)
    assert sim.take(OpenMenu) == []
    sim.gesture("BROWS_UP", False)
    assert sim.take(Release) == []
    assert sim.c.mode == Mode.TRACKING


def test_closing_the_menu_into_tracking_gives_a_moments_grace():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.c.open_menu()
    sim.tap("BROWS_UP")  # closes it
    assert sim.c.mode == Mode.TRACKING
    sim.gesture("PUCKER", True)
    assert sim.take(Press) == []
    sim.gesture("PUCKER", False)

    sim.run(1)
    sim.c.open_menu()
    sim.c.choose("settings", sim.now)
    assert sim.c.mode == Mode.TRACKING
    sim.gesture("PUCKER", True)
    assert sim.take(Press) == []
    sim.gesture("PUCKER", False)
    sim.run(GRACE_S + TICK_S)
    sim.gesture("PUCKER", True)
    assert len(sim.take(Press)) == 1


def test_menu_items_open_pages():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.c.open_menu()
    sim.c.choose("settings", sim.now)
    assert OpenPage("/mouse") in sim.c.drain()
    assert sim.c.mode == Mode.TRACKING
    sim.c.open_menu()
    sim.c.choose("recalibrate", sim.now)
    assert OpenPage("/tracking/calibrate") in sim.c.drain()
    assert sim.c.mode == Mode.PAUSED  # calibration takes the gaze


def test_the_settings_gesture_opens_the_settings():
    sim = Sim(bindings=dict(MouseConfig().bindings, settings="HEAD_NOD_UP"))
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("HEAD_NOD_UP", True)
    assert sim.take(OpenPage) == [OpenPage("/mouse")]


def test_losing_the_face_lets_go_and_ignores_gestures():
    sim = Sim(lost_after_ms=500)
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("PUCKER", True)
    sim.take()
    sim.position = None
    sim.run(0.6)
    assert sim.take(Release) == [Release("left")]
    assert sim.c.view(sim.now).lost
    sim.gesture("PUCKER", False)
    sim.gesture("PUCKER", True)
    assert sim.take(Press, Release) == []
    sim.gesture("PUCKER", False)

    # Found again: after a moment's grace
    sim.position = (10, 10)
    sim.run(0.1)
    sim.gesture("PUCKER", True)
    assert sim.take(Press) == []
    sim.gesture("PUCKER", False)
    sim.run(GRACE_S + TICK_S)
    sim.gesture("PUCKER", True)
    assert len(sim.take(Press)) == 1


def test_tracking_stopping_or_the_connection_dropping_lets_go():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("PUCKER", True)
    sim.c.set_tracking(False)
    assert sim.c.drain() == [Release("left")]
    sim.c.set_tracking(True)
    sim.run(1)
    sim.gesture("BLINK_EITHER", True)
    sim.c.set_connected(False)
    assert sim.c.drain() == [Release("right")]


def test_a_real_mouse_takes_over_for_a_while():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("PUCKER", True)
    sim.take()
    sim.c.on_external_motion(sim.now)
    assert sim.c.drain() == [Release("left")]
    sim.gesture("PUCKER", False)
    sim.position = (12, 12)
    sim.run(HANDS_OFF_S - 0.1)
    assert sim.take(Move) == []
    assert sim.c.view(sim.now).hands_off
    sim.run(0.2)
    assert sim.take(Move)  # back where the circle is


def test_double_click_while_the_left_button_is_held_does_nothing():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    sim.tap("SMILE")
    sim.gesture("PUCKER", False)
    assert sim.take(Press, Release, Click) == [
        Press("left", 400, 400),
        Release("left"),
    ]
    sim.run(1)
    sim.tap("SMILE")  # and works again after
    assert sim.take(Click) == [Click("left", 2, 400, 400)]


def test_scrolling_scrolls_what_the_user_pointed_at():
    sim = Sim(
        follow="click",
        bindings=dict(MouseConfig().bindings, scroll="HEAD_TILT_LEFT"),
    )
    sim.position = (5, 5)
    sim.run(1)
    sim.tap("SMILE")  # the pointer is left at (200, 200)
    sim.position = (20, 15)
    sim.run(1)
    sim.take()
    sim.gesture("HEAD_TILT_LEFT", True)
    sim.position = (20, 10)
    sim.run(1)
    intents = sim.take(Move, Scroll)
    assert intents[0] == Move(800, 600)
    assert sum(i.lines for i in intents if isinstance(i, Scroll)) > 0


def test_scrolling_by_looking_up_or_down():
    sim = Sim(bindings=dict(MouseConfig().bindings, scroll="HEAD_TILT_LEFT"))
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("HEAD_TILT_LEFT", True)
    # Within the circle: nothing
    sim.position = (10, 10.5)
    sim.run(0.5)
    assert sim.take(Scroll) == []
    # Above it: up, faster the farther, and the pointer stays
    sim.position = (10, 7.25)  # 1.5 cm beyond the dead zone
    sim.run(1)
    intents = sim.take()
    up = sum(i.lines for i in intents if isinstance(i, Scroll))
    assert 2 <= up <= 5
    assert not [i for i in intents if isinstance(i, Move)]
    sim.position = (10, 13)
    sim.run(1)
    assert sum(i.lines for i in sim.take(Scroll)) < 0
    sim.gesture("HEAD_TILT_LEFT", False)
    sim.run(0.5)
    assert sim.take(Move)  # following again


def test_in_joystick_modes_the_velocity_moves_the_circle():
    sim = Sim()
    sim.c.set_tracking(True, joystick_only=True)
    sim.joystick = (1.0, 0.0)
    sim.run(0.5)
    # From the center, at half the shorter side (400 px) per second, less
    # the circle's smoothing
    x = sim.c.view(sim.now).cursor[0]
    assert x == pytest.approx(500 + 200, abs=40)
    sim.c.on_position(sim.ms, (1, 1), sim.now)  # positions are ignored
    assert sim.c.view(sim.now).cursor[0] > 600


def test_new_bindings_let_go_of_held_buttons():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.gesture("PUCKER", True)
    sim.take()
    sim.c.configure(MouseConfig(diameter_mm=40))  # same bindings
    assert sim.c.drain() == []
    swapped = dict(
        MouseConfig().bindings, left_click="SMILE", double_click=None
    )
    sim.c.configure(MouseConfig(bindings=swapped))
    assert sim.c.drain() == [Release("left")]


def test_another_monitor_lets_go_and_keeps_the_circle_on_it():
    sim = Sim()
    sim.position = (20, 15)  # (800, 600)
    sim.run(1)
    sim.gesture("PUCKER", True)
    sim.take()
    small = ScreenMap(Monitor("Small", 0, 0, 640, 480), PX_PER_CM)
    sim.c.configure(screen=small)
    assert sim.c.drain() == [Release("left")]
    assert sim.c.view(sim.now).cursor == (639, 479)
    sim.gesture("PUCKER", False)
    assert sim.take(Release) == []


def test_positions_are_kept_on_the_monitor():
    sim = Sim()
    sim.position = (-5, 100)
    sim.run(0.5)
    x, y = sim.c.view(sim.now).cursor
    assert x == pytest.approx(0, abs=1) and y == pytest.approx(799, abs=1)


def test_the_circle_goes_onto_the_monitor_beside():
    right = Monitor("Right", 1000, 0, 1280, 1024)
    sim = Sim()
    sim.c.configure(screen=ScreenMap(MONITOR, PX_PER_CM, (MONITOR, right)))
    sim.position = (30, 22.5)  # (1200, 900): on the right one, low down
    sim.run(1)
    x, y = sim.c.view(sim.now).cursor
    assert x == pytest.approx(1200, abs=1) and y == pytest.approx(900, abs=1)
    sim.take()
    sim.tap("PUCKER")
    assert sim.take(Press) == [
        Press("left", pytest.approx(1200), pytest.approx(900))
    ]
    sim.position = (100, 100)  # past every edge: its corner
    sim.run(1)
    assert sim.c.view(sim.now).cursor == (
        pytest.approx(2279, abs=1),
        pytest.approx(1023, abs=1),
    )


@pytest.mark.parametrize("held_s", [0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7])
@pytest.mark.parametrize("phase", range(4))
@pytest.mark.parametrize("late_s", [0.0, 0.03])
def test_a_click_never_drags_whatever_comes_after(held_s, phase, late_s):
    # A click held up to 0.7 s (as reported), then a big look away the
    # moment it ends, whatever the frame phase and a late end event
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1 + phase * FRAME_S / 4)
    sim.take()
    sim.gesture("PUCKER", True)
    sim.run(held_s - 0.15)  # the gesture physically ends here
    sim.position = (20, 10)
    sim.run(SERVER_END_LAG_S + late_s)
    sim.gesture("PUCKER", False)
    assert sim.take(Press, Move, Release) == [
        Press("left", 400, 400),
        Release("left"),
    ]


def test_a_drag_keeps_up_and_drops_where_the_user_looked_at_the_end():
    sim = Sim()
    sim.position = (10, 10)
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    sim.position = (15, 10)  # carry it right
    sim.run(1.5)
    assert sim.take(Move)[-1].x == pytest.approx(600, abs=1)  # dragging
    # It follows the circle as it is (only smoothed), not as it was
    sim.position = (20, 10)
    sim.run(0.2)
    assert sim.take(Move)[-1].x > 780
    sim.run(1)
    sim.take()
    # Let go there, then look elsewhere while the end is on its way
    sim.position = (5, 10)
    sim.run(SERVER_END_LAG_S)
    sim.gesture("PUCKER", False)
    intents = sim.take(Move, Release)
    assert intents[-1] == Release("left")
    # Followed the look away, then went back to drop where it ended
    assert min(i.x for i in intents[:-2]) < 400
    assert intents[-2] == Move(pytest.approx(800, abs=1), pytest.approx(400))


# --- Targeting and the zoom -------------------------------------------------


class Finder:
    """A targeter that knows some controls, and is asked about clicks."""

    def __init__(self, *targets):
        self.targets = list(targets)
        self.asked = []

    def __call__(self, anchor, radius):
        self.asked.append((anchor, radius))
        return self.targets


def ready(sim, x=400, y=400):
    sim.look_at(x, y)
    sim.run(1)
    sim.take()
    return sim


def test_a_click_goes_to_the_control_beside_the_anchor():
    ok = Target((420, 390, 60, 24), "button")  # 20 px right
    finder = Finder(ok)
    sim = ready(Sim(finder))
    sim.tap("PUCKER")
    assert sim.take(Press, Release) == [
        Press("left", 427.5, 400),
        Release("left"),
    ]
    assert finder.asked == [((400, 400), 50)]
    # Outlined a moment
    sim.c.on_gesture("SMILE", True, sim.ms - 150, sim.now)
    view = sim.c.view(sim.now)
    assert view.target[:4] == (420, 390, 60, 24)
    assert sim.c.view(sim.now + 1).target is None


def test_exact_targeting_doesnt_look():
    finder = Finder(Target((420, 390, 60, 24), "button"))
    sim = ready(Sim(finder, targeting="exact"))
    sim.tap("PUCKER")
    assert sim.take(Press) == [Press("left", 400, 400)]
    assert finder.asked == []


def open_zoom(sim):
    sim.gesture("PUCKER", True)
    (opened,) = sim.take(OpenZoom)
    assert sim.c.mode == Mode.ZOOM and sim.take(Press, Click) == []
    sim.run(END_S)
    sim.gesture("PUCKER", False)  # the end of the gesture that opened it
    assert sim.take(Release) == []
    return opened.layout


TWO_BUTTONS = (
    Target((330, 390, 50, 24), "button"),  # 20 px left
    Target((430, 390, 50, 24), "button"),  # 30 px right
)


def test_unsure_opens_the_zoom_where_a_click_picks():
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    layout = open_zoom(sim)
    assert layout.magnification == 3
    view = sim.c.view(sim.now)
    assert view.zoom == layout and view.mode == Mode.ZOOM
    # The right one's middle, as the zoom shows it
    wx, wy = layout.to_window((455, 402))
    sim.look_at(wx, wy)
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    intents = sim.take()
    assert intents[0] == CloseZoom()
    assert intents[1] == Press(
        "left", pytest.approx(455, abs=0.5), pytest.approx(402, abs=0.5)
    )
    assert sim.c.mode == Mode.TRACKING
    sim.run(END_S)
    sim.gesture("PUCKER", False)
    assert sim.take(Release) == [Release("left")]


def test_a_double_click_from_the_zoom():
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    layout = open_zoom(sim)
    sim.look_at(*layout.to_window((350, 400)))
    sim.run(1)
    sim.take()
    sim.gesture("SMILE", True)
    (click,) = sim.take(Click)
    assert (click.count, round(click.x), round(click.y)) == (2, 350, 400)


def test_the_zoom_closes_on_pause_pointing_away_or_waiting():
    # The pause gesture: back to tracking, not paused
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    open_zoom(sim)
    sim.run(1)
    sim.tap("BROWS_UP")
    assert sim.take(CloseZoom) == [CloseZoom()]
    assert sim.c.mode == Mode.TRACKING

    # A click gesture pointed outside it: closes, doesn't click
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    open_zoom(sim)
    sim.look_at(900, 100)
    sim.run(1)
    sim.take()
    sim.tap("PUCKER")
    assert sim.take(CloseZoom, Press, Release) == [CloseZoom()]

    # Left alone
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    open_zoom(sim)
    sim.run(ZOOM_TIMEOUT_S)
    assert sim.take(CloseZoom) == [CloseZoom()]
    assert sim.c.mode == Mode.TRACKING

    # A real mouse
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    open_zoom(sim)
    sim.c.on_external_motion(sim.now)
    assert sim.c.drain() == [CloseZoom()]


def test_zoom_always_zooms_even_without_controls():
    sim = ready(Sim(zoom="always"))
    layout = open_zoom(sim)
    sim.look_at(*layout.to_window((410, 400)))
    sim.run(ZOOM_GRACE_S + 1)
    sim.take()
    sim.tap("PUCKER")
    (press,) = sim.take(Press)
    assert round(press.x) == 410


def test_zoom_never_clicks_the_likeliest_when_unsure():
    sim = ready(Sim(Finder(*TWO_BUTTONS), zoom="never"))
    sim.tap("PUCKER")
    intents = sim.take()
    assert not any(isinstance(i, OpenZoom) for i in intents)
    assert Press("left", 372.5, 400) in intents  # the nearer one


def test_an_early_pick_waits_for_the_eyes_to_reach_the_zoom():
    # The user looks at the magnified right button as the zoom appears,
    # and puckers at once: positions from before it showed can't say what
    # they picked, so that pucker does nothing, and the zoom stays open
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    sim.gesture("PUCKER", True)
    (opened,) = sim.take(OpenZoom)
    sim.look_at(*opened.layout.to_window((455, 402)))
    sim.run(0.4)
    sim.gesture("PUCKER", True)
    assert sim.take(Press, CloseZoom) == []
    assert sim.c.mode == Mode.ZOOM
    sim.run(END_S)
    sim.gesture("PUCKER", False)
    sim.run(0.5)
    sim.take()
    sim.gesture("PUCKER", True)
    (press,) = sim.take(Press)
    assert (round(press.x), round(press.y)) == (455, 402)


def test_a_zoom_that_cant_show_the_screen_clicks_the_likeliest():
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    sim.gesture("PUCKER", True)
    sim.take(OpenZoom)
    sim.c.zoom_failed(sim.now)
    assert sim.c.drain() == [CloseZoom(), Press("left", 372.5, 400)]
    assert sim.c.mode == Mode.TRACKING
    sim.run(END_S)
    sim.gesture("PUCKER", False)
    assert sim.take(Release) == [Release("left")]


def test_whether_the_zoom_can_open_is_asked_at_each_click():
    allowed = [False]
    sim = ready(Sim(Finder(*TWO_BUTTONS)))
    sim.c.can_zoom = lambda: allowed[0]
    sim.tap("PUCKER")
    assert sim.take(OpenZoom) == []
    allowed[0] = True
    sim.run(1)
    sim.take()
    sim.gesture("PUCKER", True)
    assert len(sim.take(OpenZoom)) == 1


def test_a_finder_out_of_time_makes_a_snap_unsure():
    class Partial(list):
        complete = False

    def finder(anchor, radius):
        return Partial([Target((420, 390, 60, 24), "button")])

    sim = ready(Sim(finder))
    sim.gesture("PUCKER", True)
    assert len(sim.take(OpenZoom)) == 1


# --- Dwell clicking ----------------------------------------------------------

DWELL_S = 0.8


def toolbar_tile(sim, kind):
    x, y, w, h = sim.c.view(sim.now).toolbar.tiles[kind]
    return (x + w / 2, y + h / 2)


def test_dwell_clicking_is_off_until_asked_for():
    sim = ready(Sim())
    sim.run(3)
    assert sim.take(Click, Press) == []
    assert sim.c.view(sim.now).toolbar is None


def settled(sim, x=400, y=400):
    """Come to (x, y) from elsewhere, a moment: not yet long enough to
    dwell click there."""
    sim.look_at(x - 150, y)
    sim.run(0.3)
    sim.look_at(x, y)
    sim.run(0.3)
    sim.take()
    return sim


def test_holding_still_clicks_once_per_look():
    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.run(DWELL_S)
    clicks = sim.take(Click)
    assert clicks == [
        Click("left", 1, pytest.approx(400, abs=1), pytest.approx(400, abs=1))
    ]
    sim.run(3)  # still: no more
    assert sim.take(Click) == []
    # A little wander is still being still
    sim.look_at(405, 403)
    sim.run(2)
    assert sim.take(Click) == []
    # Elsewhere: a new look, a new click
    sim.look_at(600, 300)
    sim.run(0.4)
    view = sim.c.view(sim.now)
    assert view.dwell and 0 < view.dwell[2] < 1  # the ring filling
    sim.run(DWELL_S)
    (click,) = sim.take(Click)
    assert (round(click.x), round(click.y)) == (600, 300)


def test_the_toolbar_picks_the_next_dwell_clicks_kind():
    sim = ready(Sim(dwell=True, dwell_ms=800))
    sim.run(DWELL_S + 0.3)
    sim.take()
    sim.look_at(*toolbar_tile(sim, "right"))
    sim.run(DWELL_S + 0.5)
    assert sim.take(Click) == []  # choosing isn't clicking
    assert sim.c.dwell_kind == "right"
    sim.look_at(300, 300)
    sim.run(DWELL_S + 0.3)
    assert [(c.button, c.count) for c in sim.take(Click)] == [("right", 1)]
    assert sim.c.dwell_kind == "left"  # one shot

    sim.look_at(*toolbar_tile(sim, "double"))
    sim.run(DWELL_S + 0.5)
    sim.look_at(500, 300)
    sim.run(DWELL_S + 0.3)
    assert [(c.button, c.count) for c in sim.take(Click)] == [("left", 2)]


def test_a_dwell_drag_presses_follows_and_drops():
    sim = ready(Sim(dwell=True, dwell_ms=800))
    sim.run(DWELL_S + 0.3)
    sim.c.choose_kind("drag")
    sim.look_at(300, 300)
    sim.run(DWELL_S + 0.3)
    assert sim.take(Press) == [
        Press("left", pytest.approx(300, abs=1), pytest.approx(300, abs=1))
    ]
    sim.look_at(500, 500)
    sim.run(0.3)
    assert sim.take(Move)[-1].x > 450  # the pointer follows the circle
    sim.run(DWELL_S)
    intents = sim.take(Move, Release)
    assert intents[-1] == Release("left")
    assert sim.c.dwell_kind == "left"


def test_off_stops_dwell_clicks_until_a_kind_is_chosen():
    sim = ready(Sim(dwell=True, dwell_ms=800))
    sim.c.choose_kind("off")
    sim.look_at(300, 300)
    sim.run(3)
    assert sim.take(Click) == []
    assert sim.c.view(sim.now).dwell is None  # no ring
    sim.look_at(*toolbar_tile(sim, "left"))
    sim.run(DWELL_S + 0.5)
    sim.look_at(300, 300)
    sim.run(DWELL_S + 0.3)
    assert len(sim.take(Click)) == 1


def test_a_gesture_click_isnt_followed_by_a_dwell_click_there():
    sim = ready(Sim(dwell=True, dwell_ms=800))
    sim.look_at(300, 300)
    sim.run(0.5)
    sim.tap("PUCKER")
    sim.run(2)
    assert sim.take(Click) == []  # the gesture pressed and let go, only
    sim.look_at(600, 300)
    sim.run(DWELL_S + 0.3)
    assert len(sim.take(Click)) == 1


def test_dwell_clicks_snap_and_pick_in_the_zoom():
    ok = Target((420, 390, 60, 24), "button")
    sim = settled(Sim(Finder(ok), dwell=True, dwell_ms=800))
    sim.run(DWELL_S)
    assert sim.take(Click) == [Click("left", 1, 427.5, 400)]

    sim = settled(Sim(Finder(*TWO_BUTTONS), dwell=True, dwell_ms=800))
    sim.run(DWELL_S)
    (opened,) = sim.take(OpenZoom)
    sim.look_at(*opened.layout.to_window((455, 402)))
    sim.run(DWELL_S + 0.3)
    intents = sim.take(CloseZoom, Click)
    assert intents[0] == CloseZoom()
    click = intents[1]
    assert click.button == "left"
    assert click.x == pytest.approx(455, abs=2)
    assert click.y == pytest.approx(402, abs=2)


def test_no_dwell_clicks_while_paused():
    sim = ready(Sim(dwell=True, dwell_ms=800))
    sim.c.pause()
    sim.run(3)
    assert sim.take(Click) == []
    assert sim.c.view(sim.now).dwell is None


def test_a_gesture_click_on_the_toolbar_chooses_its_kind():
    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.look_at(*toolbar_tile(sim, "double"))
    sim.run(0.5)  # not long enough to dwell
    sim.tap("PUCKER")
    assert sim.take(Press, Click) == []
    assert sim.c.dwell_kind == "double"


# --- Dwell clicking's edge cases (the review's) ----------------------------


def test_a_face_gone_doesnt_dwell_click_before_it_counts_as_lost():
    sim = settled(Sim(dwell=True, dwell_ms=800, lost_after_ms=2000))
    sim.position = None  # positions stop: the user turned away
    sim.run(1.5)  # not yet lost
    assert sim.take(Click) == []
    # Back where it was: a new look is needed
    sim.look_at(400, 400)
    sim.run(1.5)
    assert sim.take(Click) == []


def test_the_pause_gesture_doesnt_dwell_click():
    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.gesture("BROWS_UP", True)  # held to open the menu
    sim.run(1.5)
    assert sim.take(Click) == [] and sim.c.mode == Mode.MENU


def test_closing_the_zoom_or_the_menu_needs_a_new_look():
    sim = settled(Sim(Finder(*TWO_BUTTONS), dwell=True, dwell_ms=800))
    sim.run(DWELL_S)
    (opened,) = sim.take(OpenZoom)
    sim.look_at(*opened.layout.to_window((455, 402)))
    sim.run(0.4)
    sim.gesture("BROWS_UP", True)  # closes it
    sim.run(2)
    assert sim.take(Click) == [] and sim.c.mode == Mode.TRACKING

    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.c.open_menu()
    sim.look_at(*sim.c.view(sim.now).menu.tiles["resume"][:2])
    sim.run(3)  # the menu's dwell chooses Resume
    sim.take()
    sim.run(2)
    assert sim.take(Click) == []


def test_staying_put_in_the_zoom_doesnt_pick_its_middle():
    sim = settled(Sim(Finder(*TWO_BUTTONS), dwell=True, dwell_ms=800))
    sim.run(DWELL_S)
    assert len(sim.take(OpenZoom)) == 1
    sim.run(3)  # never looked at it
    assert sim.take(Click) == [] and sim.c.mode == Mode.ZOOM


def test_a_zoom_a_gesture_opened_picks_by_dwell_as_that_gesture():
    sim = settled(Sim(Finder(*TWO_BUTTONS), dwell=True, dwell_ms=1500))
    sim.run(0.5)  # the gesture's anchor settled, the dwell not yet done
    sim.gesture("BLINK_EITHER", True)  # right click
    (opened,) = sim.take(OpenZoom)
    sim.look_at(*opened.layout.to_window((455, 402)))
    sim.run(1.8)
    (click,) = sim.take(Click)
    assert click.button == "right"
    # Off: a dwell doesn't pick
    sim = settled(Sim(Finder(*TWO_BUTTONS), dwell=True, dwell_ms=1500))
    sim.run(0.5)
    sim.c.choose_kind("off")
    sim.gesture("PUCKER", True)
    (opened,) = sim.take(OpenZoom)
    sim.look_at(*opened.layout.to_window((455, 402)))
    sim.run(2)
    assert sim.take(Click, Press) == []


def test_a_dwell_drag_let_go_otherwise_is_back_to_left():
    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.c.choose_kind("drag")
    sim.look_at(300, 300)
    sim.run(DWELL_S + 0.3)
    assert len(sim.take(Press)) == 1
    sim.c.pause()
    assert sim.c.dwell_kind == "left"
    # A click gesture during one drops it
    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.c.choose_kind("drag")
    sim.look_at(300, 300)
    sim.run(DWELL_S + 0.3)
    sim.take()
    sim.look_at(500, 300)
    sim.run(0.5)
    sim.tap("PUCKER")
    intents = sim.take(Press, Release)
    assert intents == [Release("left")] and sim.c.dwell_kind == "left"


def test_without_the_toolbar_dwell_clicks_are_left_clicks():
    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.c.choose_kind("off")
    sim.c.configure(MouseConfig(dwell=True, dwell_ms=800, dwell_toolbar=False))
    assert sim.c.view(sim.now).toolbar is None
    assert sim.c.dwell_kind == "left"


def test_clicks_near_the_toolbar_are_for_it():
    sim = settled(Sim(dwell=True, dwell_ms=800))
    toolbar = sim.c.view(sim.now).toolbar
    x, y, w, h = toolbar.tiles["right"]
    gap_y = y + h + 3  # between Right and Drag
    sim.look_at(x + w / 2, gap_y)
    sim.run(0.5)
    sim.tap("PUCKER")
    assert sim.take(Press) == []
    assert sim.c.dwell_kind in ("right", "drag")
    # A control under the toolbar isn't snapped onto
    under = Target((x + 10, y + 10, 30, 20), "button")
    sim = settled(Sim(Finder(under), dwell=True, dwell_ms=800))
    sim.look_at(x - 30, y + 20)
    sim.run(0.5)
    sim.tap("PUCKER")
    (press,) = sim.take(Press)
    assert press.x < x  # where pointed, beside the toolbar


def test_the_toolbars_fill_drains_while_paused():
    sim = settled(Sim(dwell=True, dwell_ms=800))
    sim.look_at(*toolbar_tile(sim, "right"))
    sim.run(0.6)  # most of the way
    sim.c.pause()
    sim.run(3)
    sim.c.resume(sim.now)
    sim.run(0.1)
    assert sim.c.dwell_kind == "left"
