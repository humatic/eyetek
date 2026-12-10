"""
The mouse's state machine: positions, gestures and the clock in, intents
(move, press, release, click, scroll, open the menu...) and a view of what
to draw out. It knows nothing of Qt or the operating system, so that every
rule here is tested with plain events.

Coordinates are pixels from the calibrated monitor's top-left corner, on
it or on the monitors beside it (see screen.ScreenMap). Times: `now` is the
app's monotonic clock, in seconds; event timestamps are the server's
capture times, in ms.

The rules, in short:

- The circle follows the position, smoothed. With `follow` "always" the
  pointer follows the circle; with "click" it only moves to click.
- A click lands where the user pointed just before the gesture began: a
  facial gesture moves the face, and the gesture is only reported once it
  has lasted a moment, so the latest position is already off.
- Clicks are holds: the button goes down when the gesture starts and up
  when it ends. The pointer stays where it went down until the gesture has
  been held a moment and the circle moved away while it was, so that a
  short gesture clicks and a long one drags. Eyetek reports a gesture's end
  only a while after it stops, and users look at the next thing as soon as
  they have clicked: the circle counts as it was that while ago. A drag
  then follows the circle as it is, and drops where the circle was that
  while before the gesture's end came: where the user looked when they
  let go.
- A click goes to the likeliest control near the anchor (see targeting),
  or, when that's unsure (or the settings say always), first opens the
  zoom: a magnified view of the circle's surroundings, where the click
  gestures click what the user points at; the pause gesture, or pointing
  outside it, closes it.
- Scrolling scrolls what the user pointed at: the pointer goes there first.
- With dwell clicking on, holding the circle still a moment clicks there
  too (see dwell), as the toolbar's chosen kind (see toolbar); in the zoom,
  it picks.
- The pause gesture pauses and resumes (when it ends); held, it opens the
  menu instead. In the menu, it closes the menu, and the left-click gesture
  chooses the tile pointed at.
- While the face is lost, paused, tracking is off, or the user moves a real
  mouse, every button is let go, and gestures do nothing but pause.
"""

import enum
import math

from collections import deque
from dataclasses import dataclass
from statistics import median

from .config import HOLD_ACTIONS, MouseConfig
from .dwell import Dwell
from .menu import Menu
from .screen import distance
from .targeting import Decision, resolve, zoom_layout
from .toolbar import ONE_SHOT, Toolbar


# The positions a click is anchored to: from this long before the gesture
# was reported, to this long before (ms)
ANCHOR_WINDOW_MS = (450, 150)
POSITION_HISTORY_MS = 2000
SMOOTHING_S = 0.06  # eases the ~30 Hz positions into motion
MIN_MOVE_PX = 1.0  # smaller pointer moves aren't worth sending
# Eyetek ends a gesture only once it has stopped for this long (its
# gestures' shadow, eyetek.gestures.processor.DEFAULT_SHADOW): a gesture
# whose end hasn't come yet was still made this long ago, not surely since
SERVER_END_LAG_S = 0.4
# Plus a few frames, for the frame the end is noticed on and the event's
# trip: the circle as it was this long ago was surely while the gesture
# was still made
LOOK_BACK_S = SERVER_END_LAG_S + 0.15
# A held click starts dragging once the gesture has been made for 0.4 s
# and the circle had moved this far from the anchor (or its radius) while
# it was, both as known LOOK_BACK_S later
DRAG_DELAY_S = 0.4 + LOOK_BACK_S
DRAG_MIN_MM = 5
# Holding the pause gesture this long opens the menu: about a second of
# holding it, as its end comes SERVER_END_LAG_S late and its start was
# reported a moment (~0.15 s) after it began
MENU_HOLD_S = 1.0 + SERVER_END_LAG_S - 0.15
GRACE_S = 0.3  # after resuming or finding the face, gestures don't click
HANDS_OFF_S = 3.0  # a real mouse moved: the mouse holds off this long
JOYSTICK_SPEED = 0.5  # monitor's shorter side per second at velocity 1
JOYSTICK_STALE_S = 0.5
SCROLL_LINES_PER_CM = 3  # lines per second per cm beyond the dead zone
SCROLL_MAX_LINES = 30  # per second
FLASH_S = 0.35
TARGET_SHOWN_S = 0.5  # the control a click went to is outlined this long
ZOOM_TIMEOUT_S = 10.0  # the zoom closes, unused, after this long
# The circle is still, for dwell clicking, within this share of its
# radius (and at least this many mm) of where it settled
DWELL_RADIUS_SHARE = 0.4
DWELL_MIN_RADIUS_MM = 3
# The toolbar's tiles: this big, or a little bigger than the circle
TOOLBAR_TILE_MM = 16
DWELL = "dwell"  # what a dwell click is, where a gesture would be
DWELL_DRAG = "dwell drag"  # the hold of a drag dwell clicks make
DWELL_CLICKS = dict(
    left=("left", 1),
    double=("left", 2),
    right=("right", 1),
    middle=("middle", 1),
)
# A gesture's click, as the dwell click kind that does the same
GESTURE_KINDS = dict(
    left_click="left",
    double_click="double",
    right_click="right",
    middle_click="middle",
)
# Positions stop when the face goes, before it counts as lost: a circle
# without one for this long isn't still, it's frozen
DWELL_STALE_S = 0.15
TOOLBAR_SLACK_PX = 8  # a click this near the toolbar is for it
# A pick in the zoom is anchored on where the user looked from this long
# after it opened: before, the eyes hadn't moved to what it shows yet
ZOOM_REACTION_MS = 250


class Mode(str, enum.Enum):
    TRACKING = "tracking"
    PAUSED = "paused"
    MENU = "menu"
    ZOOM = "zoom"


# --- Intents ----------------------------------------------------------------


@dataclass(frozen=True)
class Move:
    x: float
    y: float


@dataclass(frozen=True)
class Press:
    """Move to (x, y), then press the button."""

    button: str
    x: float
    y: float


@dataclass(frozen=True)
class Release:
    button: str


@dataclass(frozen=True)
class Click:
    """Move to (x, y), then click `count` times."""

    button: str
    count: int
    x: float
    y: float


@dataclass(frozen=True)
class Scroll:
    lines: int  # positive: up


@dataclass(frozen=True)
class OpenMenu:
    pass


@dataclass(frozen=True)
class CloseMenu:
    pass


@dataclass(frozen=True)
class OpenZoom:
    """Show `layout` (targeting.ZoomLayout): its source, magnified."""

    layout: object


@dataclass(frozen=True)
class CloseZoom:
    pass


@dataclass(frozen=True)
class OpenPage:
    """Open a page of Eyetek's web app (e.g. "/mouse")."""

    path: str


@dataclass(frozen=True)
class Quit:
    pass


# --- The view ----------------------------------------------------------------


@dataclass
class View:
    """What the overlay and the menu draw."""

    mode: Mode
    cursor: tuple | None  # None until there's a position
    lost: bool  # no position lately
    running: bool  # tracking runs
    connected: bool
    hands_off: bool  # a real mouse is in use
    pressed: bool  # a button is held down
    flash: tuple | None  # (x, y, age 0..1) of the latest click
    menu: Menu | None  # while the menu is open
    message: str | None = None
    target: tuple | None = None  # (x, y, w, h, age 0..1): clicked control
    zoom: object = None  # the ZoomLayout, while the zoom is open
    dwell: tuple | None = None  # (x, y, progress 0..1) of a dwell click
    toolbar: Toolbar | None = None  # with dwell clicking on
    dwell_kind: str = "left"  # what the next dwell click does
    hidden: bool = False  # no circle or toolbar (e.g. while calibrating)


@dataclass
class _Hold:
    action: str
    button: str | None  # None: scrolling
    anchor: tuple  # where the user pointed (a drag starts away from it)
    started: float
    dragging: bool = False
    scrolled: float = 0.0  # lines not yet sent


@dataclass
class _Zoom:
    layout: object  # targeting.ZoomLayout
    opened: float
    since_ms: float  # positions from then on show where the user picks
    pending: tuple  # (gesture, action, decision, anchor) that opened it


@dataclass
class _PauseHold:
    started: float
    used: bool = False  # it opened or closed the menu: its end does nothing


@dataclass
class _Tracking:
    joystick_only: bool = False  # e.g. the Body mode: no positions
    running: bool = False
    connected: bool = False
    hidden: bool = False


class Controller:
    """
    `targeter(anchor, radius)`: the controls (targeting.Targets) around a
    click's anchor, for snapping (None: no snapping, clicks are exact).
    """

    def __init__(self, screen, config=None, targeter=None):
        self.config = config or MouseConfig()
        self.screen = screen
        self.targeter = targeter
        # Whether the screen can be grabbed, to magnify (or a callable
        # saying so: a permission may come while the mouse runs)
        self.can_zoom = True
        self.mode = Mode.TRACKING
        self._out = []
        self._tracking = _Tracking()

        self._raw = None  # latest position (px)
        self._cursor = None  # smoothed
        self._trail = deque()  # (now, cursor) over the last LOOK_BACK_S
        self._history = deque()  # (timestamp ms, x, y)
        self._last_seen = None  # when a position or joystick last came
        self._joystick = None  # (velocity, arrived)
        self._last_tick = None
        self._lost = True

        self._pointer = None  # where the pointer was last sent
        self._holds = {}  # gesture -> _Hold
        self._ignored = set()  # gestures whose start did nothing
        self._pause_hold = None
        self._grace_until = 0.0
        self._hands_off_until = 0.0
        self._flash = None  # (x, y, when)
        self._shown_target = None  # (rect, when)
        self._zoom = None  # _Zoom, while it's open
        self._menu = None
        self._mode_before_menu = Mode.TRACKING
        self._dwell = Dwell()
        self.dwell_kind = "left"
        self._toolbar = None
        self._update_toolbar()

    # --- Inputs -------------------------------------------------------------

    def configure(self, config=None, screen=None):
        """New settings, or another monitor."""
        if config is not None and config.bindings != self.config.bindings:
            self.release_all()  # a held gesture may no longer be bound
            self._pause_hold = None
        if screen is not None and screen != self.screen:
            self.release_all()
            self._close_zoom()
            self._trail.clear()
            if self._cursor is not None:
                self._cursor = screen.clamp(self._cursor)
            if self._menu is not None:
                self._menu.resize(screen.size)
            self.screen = screen
        if config is not None:
            self.config = config
            if not config.dwell:
                self._drop_dwell_drag()
                self._dwell.reset()
        self._update_toolbar()

    def _update_toolbar(self):
        """The toolbar, sized for the circle and the monitor, if it shows."""
        config = self.config
        if not (config.dwell and config.dwell_toolbar):
            # Nothing to choose another kind with: left clicks
            self._toolbar = None
            if self.dwell_kind != "left":
                self._drop_dwell_drag()
                self.dwell_kind = "left"
            return
        tile = max(
            self.screen.mm_to_px(TOOLBAR_TILE_MM),
            1.1 * self.screen.mm_to_px(config.diameter_mm),
        )
        tile = min(tile, Toolbar.fitting(self.screen.size[1]))
        dwell_s = config.dwell_ms / 1000
        toolbar = self._toolbar
        if (
            toolbar is None
            or toolbar.tile_px != tile
            or toolbar.dwell_s != dwell_s
        ):
            self._toolbar = Toolbar(self.screen.size, tile, dwell_s)
        else:
            toolbar.resize(self.screen.size)

    def choose_kind(self, kind):
        """What the next dwell click does (the toolbar's, or a click on it)."""
        if kind != "drag":
            self._drop_dwell_drag()
        self.dwell_kind = kind
        self._dwell.disarm()  # not a click where the user chose it

    def set_connected(self, connected):
        if not connected:
            self.release_all()
            self._close_zoom()
            self._pause_hold = None  # its end may never come
        self._tracking.connected = connected

    def set_tracking(self, running, joystick_only=False, hidden=False):
        """
        Whether tracking runs, and whether it gives positions. `hidden`:
        it's held off for something that needs the screen, so nothing is
        drawn either.
        """
        if not running:
            self.release_all()
            self._close_zoom()
            self._pause_hold = None
        if joystick_only != self._tracking.joystick_only:
            self._history.clear()
        self._tracking.running = running
        self._tracking.joystick_only = joystick_only
        self._tracking.hidden = hidden

    def on_position(self, timestamp_ms, xy_cm, now):
        if self._tracking.joystick_only:
            return
        point = self.screen.to_px(xy_cm)
        self._raw = self.screen.clamp(point)
        self._remember(timestamp_ms, self._raw)
        self._seen(now)

    def on_joystick(self, timestamp_ms, velocity, now):
        if not self._tracking.joystick_only:
            return
        self._joystick = (tuple(velocity), now)
        if self._raw is None:
            w, h = self.screen.size
            self._raw = (w / 2, h / 2)
        self._remember(timestamp_ms, self._raw)
        self._seen(now)

    def on_gesture(self, gesture, active, timestamp_ms, now):
        action = self.config.action_for(gesture)
        if action is None:
            return
        if active:
            self._gesture_started(gesture, action, timestamp_ms, now)
        else:
            self._gesture_ended(gesture, action, now)

    def on_external_motion(self, now):
        """Someone moved the pointer with a real mouse: hold off a while."""
        if now >= self._hands_off_until:
            self.release_all()
            self._close_zoom()
        self._hands_off_until = now + HANDS_OFF_S
        self._pointer = None  # it's wherever they put it

    # --- Commands (tray, menu) ---------------------------------------------

    def pause(self):
        if self.mode == Mode.MENU:
            self._close_menu(Mode.PAUSED)
        self._close_zoom()
        self.release_all()
        self.mode = Mode.PAUSED

    def resume(self, now):
        if self.mode == Mode.MENU:
            self._close_menu(Mode.TRACKING, now)
        self._close_zoom()
        self.mode = Mode.TRACKING
        self._grace_until = now + GRACE_S

    def toggle_pause(self, now):
        if self.mode in (Mode.TRACKING, Mode.ZOOM):
            self.pause()
        else:
            self.resume(now)

    def open_menu(self):
        if self.mode == Mode.MENU:
            return
        self.release_all()
        self._close_zoom()
        self._use_pause_hold()
        self._mode_before_menu = self.mode
        self.mode = Mode.MENU
        self._menu = Menu(self.screen.size)
        self._out.append(OpenMenu())

    def choose(self, item, now):
        """A menu tile was chosen (by dwell, gesture, or a real click)."""
        if self.mode != Mode.MENU:
            return
        if item == "resume":
            self.resume(now)
        elif item == "settings":
            self._close_menu(self._mode_before_menu, now)
            self._out.append(OpenPage("/mouse"))
        elif item == "recalibrate":
            self._close_menu(Mode.PAUSED)  # calibration needs the gaze
            self._out.append(OpenPage("/tracking/calibrate"))
        elif item == "quit":
            self._close_menu(Mode.PAUSED)
            self._out.append(Quit())

    def release_all(self):
        """Let go of every button, and stop scrolling."""
        if DWELL_DRAG in self._holds:
            self.dwell_kind = "left"  # the drop it was for won't come
        for hold in self._holds.values():
            if hold.button:
                self._out.append(Release(hold.button))
        # Their ends are of no interest now
        self._ignored.update(self._holds)
        self._holds.clear()

    # --- The clock ----------------------------------------------------------

    def tick(self, now):
        """Advance to `now`; returns the intents to carry out."""
        dt = (
            0.0 if self._last_tick is None else max(0.0, now - self._last_tick)
        )
        self._last_tick = now
        self._check_lost(now)
        self._steer(dt, now)
        self._smooth(dt)
        self._remember_cursor(now)

        hold = self._pause_hold
        if hold and not hold.used and self.mode != Mode.MENU:
            if now - hold.started >= MENU_HOLD_S:
                self.open_menu()

        # Dwell clicks count stillness only while positions come, and not
        # while the pause gesture is being made
        dwelling = (
            self.config.dwell
            and not self._lost
            and self._last_seen is not None
            and now - self._last_seen <= DWELL_STALE_S
            and self._pause_hold is None
        )
        if self.mode == Mode.MENU:
            chosen = self._menu.update(
                None if self._lost else self._cursor, now
            )
            if chosen:
                self.choose(chosen, now)
            self._no_dwell(now)
        elif self.mode == Mode.ZOOM:
            if now - self._zoom.opened >= ZOOM_TIMEOUT_S:
                self._close_zoom(now)
            elif dwelling and self.dwell_kind != "off":
                self._dwell_in_zoom(now)
            else:
                self._no_dwell(now)
        elif self._can_act(now):
            self._follow(dt, now)
            if dwelling:
                self._dwell_tick(now)
            else:
                self._no_dwell(now)
        else:
            self._no_dwell(now)
        return self.drain()

    def drain(self):
        out, self._out = self._out, []
        return out

    def view(self, now):
        flash = None
        if self._flash is not None:
            x, y, when = self._flash
            age = (now - when) / FLASH_S
            if age < 1:
                flash = (x, y, age)
        dwell = None
        if self.config.dwell and self.mode in (Mode.TRACKING, Mode.ZOOM):
            progress = self._dwell.progress(now, self.config.dwell_ms / 1000)
            if progress and self.dwell_kind != "off" and self._cursor:
                dwell = (*self._dwell.anchor, progress)
        target = None
        if self._shown_target is not None:
            rect, when = self._shown_target
            age = (now - when) / TARGET_SHOWN_S
            if age < 1:
                target = (*rect, age)
        return View(
            mode=self.mode,
            cursor=self._cursor,
            lost=self._lost,
            running=self._tracking.running,
            connected=self._tracking.connected,
            hands_off=now < self._hands_off_until,
            pressed=any(h.button for h in self._holds.values()),
            flash=flash,
            menu=self._menu,
            target=target,
            zoom=self._zoom.layout if self._zoom else None,
            dwell=dwell,
            toolbar=self._toolbar,
            dwell_kind=self.dwell_kind,
            hidden=self._tracking.hidden,
        )

    # --- Inside -------------------------------------------------------------

    def _seen(self, now):
        self._last_seen = now
        if self._lost:
            self._lost = False
            self._grace_until = now + GRACE_S

    def _remember(self, timestamp_ms, point):
        self._history.append((timestamp_ms, *point))
        while (
            self._history
            and timestamp_ms - self._history[0][0] > POSITION_HISTORY_MS
        ):
            self._history.popleft()

    def _remember_cursor(self, now):
        """Keep where the circle was LOOK_BACK_S ago, and since."""
        if self._cursor is None:
            return
        self._trail.append((now, self._cursor))
        while len(self._trail) > 1 and self._trail[1][0] <= now - LOOK_BACK_S:
            self._trail.popleft()

    def _cursor_lagged(self, now):
        """Where the circle was LOOK_BACK_S ago (None: not known)."""
        if self._trail and self._trail[0][0] <= now - LOOK_BACK_S:
            return self._trail[0][1]
        return None

    def _check_lost(self, now):
        if self._lost or self._last_seen is None:
            return
        if now - self._last_seen > self.config.lost_after_ms / 1000:
            self._lost = True
            self.release_all()
            self._pause_hold = None

    def _steer(self, dt, now):
        """In joystick modes, the velocity moves the position."""
        if not self._tracking.joystick_only or self._joystick is None:
            return
        velocity, arrived = self._joystick
        if now - arrived > JOYSTICK_STALE_S or self._raw is None:
            return
        w, h = self.screen.size
        step = JOYSTICK_SPEED * min(w, h) * dt
        self._raw = self.screen.clamp(
            (
                self._raw[0] + velocity[0] * step,
                self._raw[1] + velocity[1] * step,
            )
        )

    def _smooth(self, dt):
        if self._raw is None:
            return
        if self._cursor is None:
            self._cursor = self._raw
            return
        k = 1 - math.exp(-dt / SMOOTHING_S) if dt > 0 else 0.0
        self._cursor = (
            self._cursor[0] + (self._raw[0] - self._cursor[0]) * k,
            self._cursor[1] + (self._raw[1] - self._cursor[1]) * k,
        )

    def _can_act(self, now):
        """Whether the pointer may move and gestures may click."""
        return (
            self.mode == Mode.TRACKING
            and not self._lost
            and self._cursor is not None
            and self._tracking.running
            and self._tracking.connected
            and now >= self._hands_off_until
        )

    def _follow(self, dt, now):
        """Move the pointer with the circle, drag, or scroll."""
        frozen = False  # a hold keeps the pointer where it is
        for hold in self._holds.values():
            if hold.button is None:
                self._scroll(hold, dt)
                frozen = True
            elif not hold.dragging:
                self._maybe_drag(hold, now)
                frozen = frozen or not hold.dragging
        dragging = any(h.dragging for h in self._holds.values())
        if frozen:
            return
        if dragging or self.config.follow == "always":
            self._move(self._cursor)

    def _maybe_drag(self, hold, now):
        """
        Start dragging once the circle had moved away while the gesture was
        surely still made: Eyetek ends a gesture SERVER_END_LAG_S after it
        stops, so the circle's latest moves may come after the gesture (see
        LOOK_BACK_S).
        """
        if now - hold.started < DRAG_DELAY_S:
            return
        then = self._cursor_lagged(now)
        threshold = max(
            self.screen.mm_to_px(DRAG_MIN_MM),
            self.screen.mm_to_px(self.config.diameter_mm) / 2,
        )
        if then is not None and distance(then, hold.anchor) >= threshold:
            hold.dragging = True

    def _scroll(self, hold, dt):
        dead = self.screen.mm_to_px(self.config.diameter_mm) / 2
        dy = self._cursor[1] - hold.anchor[1]
        beyond = abs(dy) - dead
        if beyond <= 0:
            hold.scrolled = 0.0
            return
        cm = beyond / self.screen.px_per_cm
        speed = min(SCROLL_MAX_LINES, SCROLL_LINES_PER_CM * cm)
        hold.scrolled += (-1 if dy > 0 else 1) * speed * dt  # above: up
        lines = int(hold.scrolled)
        if lines:
            hold.scrolled -= lines
            self._out.append(Scroll(lines))

    def _move(self, point):
        if self._pointer is not None and distance(point, self._pointer) < (
            MIN_MOVE_PX
        ):
            return
        self._pointer = point
        self._out.append(Move(*point))

    def _anchor(self, timestamp_ms, since_ms=None):
        """
        Where the user pointed just before a gesture began (from positions
        from `since_ms` on, given; None if there are none).
        """
        first, last = ANCHOR_WINDOW_MS
        history = self._history
        if since_ms is not None:
            history = [p for p in history if p[0] >= since_ms]
        window = [
            (x, y)
            for t, x, y in history
            if timestamp_ms - first <= t <= timestamp_ms - last
        ]
        if window:
            point = (
                median(p[0] for p in window),
                median(p[1] for p in window),
            )
            return self.screen.clamp(point)
        before = [(x, y) for t, x, y in history if t <= timestamp_ms - last]
        if before:
            return before[-1]
        return self._cursor if since_ms is None else None

    def _gesture_started(self, gesture, action, timestamp_ms, now):
        self._ignored.discard(gesture)
        if action == "pause" and self.mode == Mode.ZOOM:
            # Closes the zoom, and its end does nothing more
            self._close_zoom(now)
            self._pause_hold = _PauseHold(now, used=True)
            return
        if action == "pause":
            self._pause_hold = _PauseHold(now)
            return
        if action == "settings":
            self._out.append(OpenPage("/mouse"))
            return
        if self.mode == Mode.ZOOM:
            self._zoom_gesture(gesture, action, timestamp_ms, now)
            return
        if self.mode == Mode.MENU:
            if action == "left_click" and not self._lost:
                item = self._menu.item_at(self._anchor(timestamp_ms))
                if item:
                    self.choose(item, now)
            self._ignored.add(gesture)
            return
        if not self._can_act(now) or now < self._grace_until:
            self._ignored.add(gesture)
            return
        anchor = self._anchor(timestamp_ms)
        if anchor is None:
            self._ignored.add(gesture)
            return
        if action == "scroll":
            self._move(anchor)  # scroll what the user pointed at
            self._holds[gesture] = _Hold(action, None, anchor, now)
            return
        if self._toolbar is not None and (
            action == "double_click" or action in HOLD_ACTIONS
        ):
            kind = self._toolbar_kind_near(anchor)
            if kind:  # a click on the toolbar chooses its kind
                self.choose_kind(kind)
                self._ignored.add(gesture)
                return
        if DWELL_DRAG in self._holds and (
            action == "double_click" or action in HOLD_ACTIONS
        ):
            # A click during a dwell drag drops it, where the user pointed
            del self._holds[DWELL_DRAG]
            self._move(anchor)
            self._click_at(anchor, now)
            self._out.append(Release("left"))
            self.dwell_kind = "left"
            self._ignored.add(gesture)
            return
        if action == "double_click" and any(
            h.button == "left" for h in self._holds.values()
        ):
            # Its clicks would let go of the held button
            self._ignored.add(gesture)
            return
        if action != "double_click" and action not in HOLD_ACTIONS:
            return
        decision = self._target(anchor)
        can_zoom = (
            self.can_zoom() if callable(self.can_zoom) else self.can_zoom
        )
        zoom = self.config.zoom if can_zoom else "never"
        if zoom == "always" or (zoom == "when_unsure" and decision.unsure):
            self._open_zoom((gesture, action, decision, anchor), now)
            self._ignored.add(gesture)  # its end, as it was used
            return
        self._click(gesture, action, decision, anchor, now)

    def _click(self, gesture, action, decision, anchor, now):
        """Click (or press) at the decision's point."""
        self._dwell.disarm()  # one click per look
        point = decision.point
        self._click_at(point, now)
        if decision.target is not None:
            self._shown_target = (decision.target.rect, now)
        if action == "double_click":
            self._out.append(Click("left", 2, *point))
            self._ignored.add(gesture)
        else:
            button = HOLD_ACTIONS[action]
            self._holds[gesture] = _Hold(action, button, anchor, now)
            self._out.append(Press(button, *point))

    def _target(self, anchor):
        """Where a click anchored at `anchor` goes."""
        if self.config.targeting == "exact" or self.targeter is None:
            return Decision(anchor)
        radius = self.screen.mm_to_px(self.config.diameter_mm) / 2
        found = self.targeter(anchor, radius) or ()
        # A finder out of time may not have looked all around
        complete = getattr(found, "complete", True)
        decision = resolve(anchor, radius, found, complete)
        if self._toolbar is not None and _inside(
            self._toolbar.rect, decision.point
        ):
            # A control under the toolbar can't be clicked: where pointed
            return Decision(anchor)
        return decision

    # --- Dwell clicking -----------------------------------------------------

    def _new_look(self):
        """The next dwell click needs the circle to move first."""
        self._dwell.reset()

    def _no_dwell(self, now):
        """Not dwelling now: a new look later, and the toolbar drains."""
        self._new_look()
        if self._toolbar is not None:
            self._toolbar.update(None, now)

    def _toolbar_kind_near(self, point):
        """The toolbar's tile at or nearest a point on or near it."""
        toolbar = self._toolbar
        x, y, w, h = toolbar.rect
        slack = TOOLBAR_SLACK_PX
        if not _inside(
            (x - slack, y - slack, w + 2 * slack, h + 2 * slack), point
        ):
            return None
        return min(
            toolbar.tiles,
            key=lambda kind: _rect_distance(toolbar.tiles[kind], point),
        )

    def _dwell_radius(self):
        radius = self.screen.mm_to_px(self.config.diameter_mm) / 2
        return max(
            self.screen.mm_to_px(DWELL_MIN_RADIUS_MM),
            DWELL_RADIUS_SHARE * radius,
        )

    def _dwell_tick(self, now):
        """The toolbar's dwell, else a dwell click where the circle stays."""
        cursor = self._cursor
        toolbar = self._toolbar
        if toolbar is not None:
            chosen = toolbar.update(cursor, now)
            if chosen:
                self.choose_kind(chosen)
            if toolbar.item_at(cursor):
                self._dwell.disarm()  # on the toolbar: no click there
                return
        if self.dwell_kind == "off":
            return
        if any(key != DWELL_DRAG for key in self._holds):
            self._dwell.disarm()  # a gesture holds a button, or scrolls
            return
        point = self._dwell.update(
            cursor, now, self._dwell_radius(), self.config.dwell_ms / 1000
        )
        if point is not None:
            self._dwell_click(point, now)

    def _dwell_click(self, point, now):
        if DWELL_DRAG in self._holds:  # the drop: just where it dwelled
            del self._holds[DWELL_DRAG]
            self._move(point)
            self._click_at(point, now)
            self._out.append(Release("left"))
            self.dwell_kind = "left"
            return
        decision = self._target(point)
        can_zoom = (
            self.can_zoom() if callable(self.can_zoom) else self.can_zoom
        )
        zoom = self.config.zoom if can_zoom else "never"
        if zoom == "always" or (zoom == "when_unsure" and decision.unsure):
            self._open_zoom((DWELL, self.dwell_kind, decision, point), now)
            return
        self._dwell_act(self.dwell_kind, decision, point, now)

    def _dwell_act(self, kind, decision, anchor, now):
        """A dwell click of `kind` at the decision's point."""
        point = decision.point
        self._click_at(point, now)
        if decision.target is not None:
            self._shown_target = (decision.target.rect, now)
        if kind == "drag":
            # Down until the next dwell, the pointer following the circle
            hold = _Hold("drag", "left", anchor, now, dragging=True)
            self._holds[DWELL_DRAG] = hold
            self._out.append(Press("left", *point))
            return
        button, count = DWELL_CLICKS.get(kind, DWELL_CLICKS["left"])
        self._out.append(Click(button, count, *point))
        if kind in ONE_SHOT:
            self.dwell_kind = "left"

    def _drop_dwell_drag(self):
        """Let go of a drag dwell clicks hold, where the pointer is."""
        if self._holds.pop(DWELL_DRAG, None) is not None:
            self._out.append(Release("left"))
            self.dwell_kind = "left"

    def _dwell_in_zoom(self, now):
        """A dwell in the zoom picks there, as the click that opened it
        (a dwell's kind, or the gesture's click); outside, it closes it."""
        point = self._dwell.update(
            self._cursor,
            now,
            self._dwell_radius(),
            self.config.dwell_ms / 1000,
        )
        if point is None:
            return
        layout = self._zoom.layout
        if not layout.contains(point):
            self._close_zoom(now)
            return
        gesture, action, _, _ = self._zoom.pending
        kind = action if gesture == DWELL else GESTURE_KINDS[action]
        source = self.screen.clamp(layout.to_source(point))
        self._close_zoom()
        if self._can_act(now):
            self._dwell_act(kind, Decision(source), point, now)

    # --- The zoom -----------------------------------------------------------

    def _open_zoom(self, pending, now):
        anchor = pending[3]
        radius = self.screen.mm_to_px(self.config.diameter_mm) / 2
        layout = zoom_layout(
            anchor,
            radius,
            self.config.magnification,
            self.screen.area_at(anchor),
        )
        self.release_all()
        # A dwell in it needs a look at it first: the circle is still on the
        # unsure point it opened for
        self._new_look()
        latest = self._history[-1][0] if self._history else 0
        self._zoom = _Zoom(layout, now, latest + ZOOM_REACTION_MS, pending)
        self.mode = Mode.ZOOM
        self._grace_until = now + GRACE_S
        self._out.append(OpenZoom(layout))

    def zoom_failed(self, now):
        """
        The zoom couldn't show the screen (e.g. no permission to grab it):
        closed, and the click that opened it goes to the likeliest control.
        """
        if self._zoom is None:
            return
        gesture, action, decision, anchor = self._zoom.pending
        self._close_zoom()
        if not self._can_act(now):
            return
        if gesture == DWELL:
            self._dwell_act(action, decision, anchor, now)
        else:
            self._ignored.discard(gesture)
            self._click(gesture, action, decision, anchor, now)

    def _close_zoom(self, now=None):
        """Back to tracking (after a grace, given `now`)."""
        if self._zoom is None:
            return
        self._zoom = None
        self._new_look()  # not a click where the zoom showed something
        if self.mode == Mode.ZOOM:
            self.mode = Mode.TRACKING
        if now is not None:
            self._grace_until = now + GRACE_S
        self._out.append(CloseZoom())

    def _zoom_gesture(self, gesture, action, timestamp_ms, now):
        """
        A click gesture in the zoom: on what it shows where the user
        pointed (exactly: the zoom is for picking); outside it, it closes.
        """
        self._ignored.add(gesture)
        if action != "double_click" and action not in HOLD_ACTIONS:
            return
        if self._lost or now < self._grace_until:
            return
        layout = self._zoom.layout
        anchor = self._anchor(timestamp_ms, self._zoom.since_ms)
        if anchor is None:
            return  # too soon to tell what the user picks: still open
        if not layout.contains(anchor):
            self._close_zoom(now)
            return
        self._close_zoom()
        if not self._can_act(now):
            return
        self._ignored.discard(gesture)
        point = self.screen.clamp(layout.to_source(anchor))
        self._click(gesture, action, Decision(point), anchor, now)

    def _gesture_ended(self, gesture, action, now):
        if action == "pause":
            hold, self._pause_hold = self._pause_hold, None
            if hold is not None and not hold.used:
                if self.mode == Mode.MENU:
                    self._close_menu(self._mode_before_menu, now)
                else:
                    self.toggle_pause(now)
            return
        if gesture in self._ignored:
            self._ignored.discard(gesture)
            return
        hold = self._holds.pop(gesture, None)
        if hold is None or not hold.button:
            return
        if hold.dragging and self._can_act(now):
            # The user let go a while ago (see LOOK_BACK_S), and may have
            # looked on since: drop where they looked then
            self._move(self._cursor_lagged(now) or self._cursor)
        self._out.append(Release(hold.button))

    def _click_at(self, point, now):
        self._pointer = point
        self._flash = (*point, now)

    def _use_pause_hold(self):
        """A held pause gesture opens or closes the menu once at most."""
        if self._pause_hold is not None:
            self._pause_hold.used = True

    def _close_menu(self, mode, now=None):
        """Back to `mode`; to tracking (`now` given), after a grace."""
        self._use_pause_hold()
        self._menu = None
        self.mode = mode
        if mode == Mode.TRACKING:
            self._grace_until = now + GRACE_S
        self._out.append(CloseMenu())


def _inside(rect, point):
    x, y, w, h = rect
    return x <= point[0] <= x + w and y <= point[1] <= y + h


def _rect_distance(rect, point):
    x, y, w, h = rect
    dx = max(x - point[0], 0.0, point[0] - (x + w))
    dy = max(y - point[1], 0.0, point[1] - (y + h))
    return math.hypot(dx, dy)
