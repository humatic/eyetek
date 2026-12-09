"""
Linux: the controls near a point, from AT-SPI, the accessibility tree that
GTK, Qt, Firefox, Chromium and others publish on D-Bus (through jeepney).

AT-SPI has no idea which window is on top, so the window under the point
comes from X11's stacking order, its process from _NET_WM_PID, and the
application with that process (else any) is asked about its window that
matches the X window. On a window's title bar, or an open menu (GTK 3
leaves those out of the tree), it finds nothing, and the pixels are
looked at instead.

Coordinates are the screen's (X11's root window's) pixels. Apps answer
in their own: scaled ones on a scaled desktop (GTK 3, Qt), relative to
their window (GTK 4); each window's are matched to the X window's. Under
Wayland apps don't know where their windows are, so there's no finder.
"""

import logging
import os
import time

from dataclasses import dataclass

from .a11y import Found, samples
from .base import BackendError


logger = logging.getLogger(__name__)

REGISTRY = "org.a11y.atspi.Registry"
ROOT = "/org/a11y/atspi/accessible/root"
NULL = "/org/a11y/atspi/null"
ACCESSIBLE = "org.a11y.atspi.Accessible"
COMPONENT = "org.a11y.atspi.Component"
PROPERTIES = "org.freedesktop.DBus.Properties"
COORDS_SCREEN = 0  # ATSPI_COORD_TYPE_SCREEN
CALL_TIMEOUT_S = 0.05  # a hung app can't hold up a click longer
MAX_DEPTH = 40
# An app's window matches the X window it's in when their sizes agree to
# this (px, and share), once scaled: client-side shadows, rounding
MATCH_SLACK_PX, MATCH_SLACK_SHARE = 64, 0.1

# AtspiRole -> what it is (atspi-constants.h)
ROLES = {
    43: "button",  # PUSH_BUTTON
    62: "button",  # TOGGLE_BUTTON
    129: "button",  # PUSH_BUTTON_MENU
    7: "check box",
    44: "radio button",
    88: "link",
    35: "menu item",
    8: "menu item",  # CHECK_MENU_ITEM
    45: "menu item",  # RADIO_MENU_ITEM
    33: "menu item",  # MENU (a submenu's item, in its parent)
    37: "tab",  # PAGE_TAB
    11: "combo box",
    52: "spin button",
    51: "slider",
    32: "list item",
    91: "tree item",
    56: "cell",  # TABLE_CELL
    26: "icon",
    13: "icon",  # DESKTOP_ICON
    79: "text",  # ENTRY
    40: "text",  # PASSWORD_TEXT
    60: "text",  # TERMINAL
}
EDITABLE_ONLY = {61: "text"}  # TEXT: a field when it's editable
TOP_LEVEL_ROLES = {23, 69, 16, 28}  # FRAME, WINDOW, DIALOG, INTERNAL_FRAME

# AtspiStateType bits
ACTIVE, DEFUNCT, EDITABLE, ENABLED = 1, 6, 7, 8
SENSITIVE, SHOWING = 24, 25


def _has(states, bit):
    return bool(states[bit // 32] >> (bit % 32) & 1) if states else False


def _contains(rect, point):
    x, y, w, h = rect
    return x <= point[0] < x + w and y <= point[1] < y + h


class _OutOfTime(Exception):
    pass


@dataclass(frozen=True)
class _Units:
    """
    An app window's coordinates, against the screen's: screen = app *
    scale + offset.
    """

    scale: float = 1.0
    offset: tuple = (0.0, 0.0)

    def to_app(self, point):
        return (
            (point[0] - self.offset[0]) / self.scale,
            (point[1] - self.offset[1]) / self.scale,
        )

    def to_screen(self, rect):
        x, y, w, h = rect
        s, (ox, oy) = self.scale, self.offset
        return (x * s + ox, y * s + oy, w * s, h * s)


def _units(extents, rect):
    """
    (the _Units, how far off they place the window) for an app's window
    whose extents are `extents` in an X window at `rect`, or None if they
    can't be the same window. The app's are the screen's own (maybe
    scaled: GTK 3, Qt) when they place the window about where X does,
    else relative to the window (GTK 4).
    """
    if extents[2] <= 0 or extents[3] <= 0:
        return None
    scale = rect[2] / extents[2]
    if abs(scale - 1) < 0.03:
        scale = 1.0
    if not 0.5 <= scale <= 4:
        return None
    slack = max(MATCH_SLACK_PX, MATCH_SLACK_SHARE * rect[3])
    if abs(extents[3] * scale - rect[3]) > slack:
        return None
    off = abs(extents[0] * scale - rect[0]) + abs(extents[1] * scale - rect[1])
    if off <= 2 * slack:  # the screen's, maybe scaled
        return _Units(scale), off
    offset = (rect[0] - extents[0] * scale, rect[1] - extents[1] * scale)
    return _Units(scale, offset), off


class AtspiFinder:
    """
    `find(center, radius, budget_s)`: the controls (rect, kind, name)
    around `center`, rects in screen pixels.
    """

    name = "AT-SPI"

    def __init__(self):
        try:
            from jeepney import DBusAddress, new_method_call
            from jeepney.io.blocking import open_dbus_connection
            from jeepney.wrappers import unwrap_msg
        except ImportError as e:
            raise BackendError(f"jeepney isn't installed ({e})")
        self._address, self._call = DBusAddress, new_method_call
        self._unwrap = unwrap_msg
        try:
            with open_dbus_connection(bus="SESSION") as session:
                reply = session.send_and_get_reply(
                    new_method_call(
                        DBusAddress(
                            "/org/a11y/bus",
                            bus_name="org.a11y.Bus",
                            interface="org.a11y.Bus",
                        ),
                        "GetAddress",
                    ),
                    timeout=1,
                )
                address = unwrap_msg(reply)[0]
            self._bus = open_dbus_connection(bus=address)
        except Exception as e:
            raise BackendError(f"No accessibility bus: {e}")
        self._pids = {}  # bus name -> process
        self._stack = _x_stack()
        self._deadline = None  # the current query's
        # The mouse's own windows' X ids (they let clicks through)
        self.own_windows = set

    def close(self):
        self._bus.close()
        if self._stack is not None:
            self._stack.close()

    # --- D-Bus ---------------------------------------------------------------

    def _ask(self, ref, interface, method, signature=None, body=()):
        bus_name, path = ref
        address = self._address(path, bus_name=bus_name, interface=interface)
        reply = self._bus.send_and_get_reply(
            self._call(address, method, signature, body),
            timeout=self._timeout(),
        )
        return self._unwrap(reply)

    def _timeout(self):
        """A call's timeout: never past the query's deadline."""
        if self._deadline is None:
            return CALL_TIMEOUT_S
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise _OutOfTime()
        return min(CALL_TIMEOUT_S, left)

    def _children(self, ref):
        return [tuple(r) for r in self._ask(ref, ACCESSIBLE, "GetChildren")[0]]

    def _role(self, ref):
        return self._ask(ref, ACCESSIBLE, "GetRole")[0]

    def _states(self, ref):
        return self._ask(ref, ACCESSIBLE, "GetState")[0]

    def _extents(self, ref):
        return tuple(
            self._ask(ref, COMPONENT, "GetExtents", "u", (COORDS_SCREEN,))[0]
        )

    def _name(self, ref):
        body = self._ask(ref, PROPERTIES, "Get", "ss", (ACCESSIBLE, "Name"))
        return body[0][1]

    def _child_at(self, ref, point):
        child = self._ask(
            ref,
            COMPONENT,
            "GetAccessibleAtPoint",
            "iiu",
            (round(point[0]), round(point[1]), COORDS_SCREEN),
        )[0]
        child = tuple(child)
        return None if child[1] == NULL or child == ref else child

    def _pid(self, bus_name):
        if bus_name not in self._pids:
            try:
                address = self._address(
                    "/org/freedesktop/DBus",
                    bus_name="org.freedesktop.DBus",
                    interface="org.freedesktop.DBus",
                )
                reply = self._bus.send_and_get_reply(
                    self._call(
                        address,
                        "GetConnectionUnixProcessID",
                        "s",
                        (bus_name,),
                    ),
                    timeout=self._timeout(),
                )
                self._pids[bus_name] = self._unwrap(reply)[0]
            except _OutOfTime:
                raise
            except Exception:
                self._pids[bus_name] = None
        return self._pids[bus_name]

    # --- Finding -----------------------------------------------------------

    def _shown_windows(self, pid=None):
        """[(ref, states, extents)]: shown top-level windows, of `pid`'s
        applications (None: every application's but the mouse's)."""
        own = os.getpid()
        shown = []
        for app in self._children((REGISTRY, ROOT)):
            app_pid = self._pid(app[0])
            if app_pid == own or (pid is not None and app_pid != pid):
                continue
            try:
                windows = self._children(app)
            except _OutOfTime:
                raise
            except Exception:
                continue
            for window in windows:
                try:
                    states = self._states(window)
                    if not _has(states, SHOWING) or _has(states, DEFUNCT):
                        continue
                    shown.append((window, states, self._extents(window)))
                except _OutOfTime:
                    raise
                except Exception:
                    continue
        return shown

    def _window_at(self, point):
        """(the app window at a point, its _Units), or None: nothing to ask
        (a title bar, a menu, an app without a tree)."""
        top = None
        if self._stack is not None:
            top = self._stack.top_at(point, self.own_windows())
        if top is None:  # no X11 to say: the apps' own, the active first
            found = [
                (not _has(states, ACTIVE), ext[2] * ext[3], ref)
                for ref, states, ext in self._shown_windows()
                if _contains(ext, point)
            ]
            return (min(found)[2], _Units()) if found else None
        if top.kind != "client" or top.pid is None:
            return None
        # Its app's (none: it has no tree, e.g. a browser with its
        # accessibility off): the window placed most like the X window
        best = None
        for ref, _, extents in self._shown_windows(top.pid):
            matched = _units(extents, top.rect)
            if matched is None:
                continue
            units, off = matched
            if not _contains(extents, units.to_app(point)):
                continue
            if best is None or off < best[0]:
                best = (off, ref, units)
        return best[1:] if best else None

    def find(self, center, radius, budget_s=0.06):
        """The controls around `center`: a Found [(rect, kind, name)]."""
        self._deadline = time.monotonic() + budget_s
        found = {}
        try:
            return self._find(center, radius, found)
        except _OutOfTime:
            return Found.partial(found.values())
        finally:
            self._deadline = None

    def _find(self, center, radius, found):
        at = self._window_at(center)
        if at is None:
            return Found()
        window, units = at
        info = {}  # ref -> (role, states, extents in the app's units)

        def describe(ref):
            if ref not in info:
                info[ref] = (
                    self._role(ref),
                    self._states(ref),
                    self._extents(ref),
                )
            return info[ref]

        app_center = units.to_app(center)
        chain = [window]  # the anchor's, from its window down
        for point in samples(app_center, radius / units.scale):
            if any(_contains(rect, point) for rect, _, _ in found.values()):
                continue  # in a control found already
            # Down from the deepest of the anchor's that holds the point
            start = window
            for ref in reversed(chain):
                try:
                    if _contains(describe(ref)[2], point):
                        start = ref
                        break
                except _OutOfTime:
                    raise
                except Exception:
                    continue
            path = [start]
            try:
                for _ in range(MAX_DEPTH):
                    child = self._child_at(path[-1], point)
                    if child is None:
                        break
                    path.append(child)
            except _OutOfTime:
                raise
            except Exception:
                pass  # what was found so far
            if point == app_center:
                chain = path
            self._take(reversed(path), describe, found)
        return Found(
            (units.to_screen(rect), kind, name)
            for rect, kind, name in found.values()
        )

    def _take(self, refs, describe, found):
        """The deepest control among `refs` (a path, deepest first), in
        the app's units."""
        for ref in refs:
            try:
                role, states, rect = describe(ref)
            except _OutOfTime:
                raise
            except Exception:
                continue
            if role in TOP_LEVEL_ROLES:
                return
            kind = ROLES.get(role)
            if kind is None and role in EDITABLE_ONLY:
                if _has(states, EDITABLE):
                    kind = EDITABLE_ONLY[role]
            if kind is None:
                continue
            if not _has(states, SHOWING) or not (
                _has(states, SENSITIVE) or _has(states, ENABLED)
            ):
                return  # e.g. a greyed out button: nothing to click
            if rect[2] <= 0 or rect[3] <= 0:
                return
            if ref not in found:
                try:
                    name = self._name(ref)
                except _OutOfTime:
                    raise
                except Exception:
                    name = ""
                found[ref] = (rect, kind, name)
            return

    @staticmethod
    def apps_publish():
        """
        Whether the desktop asks every app to publish its controls (its
        accessibility switch, org.a11y.Status.IsEnabled; GNOME's
        toolkit-accessibility): GTK apps do anyway, but Chromium,
        Electron and Qt apps only then. None: can't tell.
        """
        try:
            from jeepney import DBusAddress, Properties
            from jeepney.io.blocking import open_dbus_connection

            status = DBusAddress(
                "/org/a11y/bus",
                bus_name="org.a11y.Bus",
                interface="org.a11y.Status",
            )
            with open_dbus_connection(bus="SESSION") as session:
                reply = session.send_and_get_reply(
                    Properties(status).get("IsEnabled"), timeout=1
                )
            return bool(reply.body[0][1])
        except Exception:
            return None

    @classmethod
    def check(cls):
        try:
            finder = cls()
        except BackendError as e:
            return False, str(e)
        try:
            apps = finder._children((REGISTRY, ROOT))
        except Exception as e:
            return False, f"the accessibility registry doesn't answer: {e}"
        finally:
            finder.close()
        return True, f"{len(apps)} application(s) on the accessibility bus"


@dataclass(frozen=True)
class _Top:
    """
    What's on top at a point: an app's window ("client", its rect and
    process), its frame's title bar or border ("frame"), or a window
    the window manager doesn't manage ("popup": a menu, a tooltip).
    """

    kind: str
    pid: int | None = None
    rect: tuple = (0, 0, 0, 0)


class _XStack:
    """X11: the top window at a point, from the stacking order."""

    def __init__(self):
        from Xlib import X, display

        self._X = X
        self._display = display.Display()
        self._root = self._display.screen().root
        atom = self._display.intern_atom
        self._wm_state = atom("WM_STATE")
        self._pid_atom = atom("_NET_WM_PID")
        self._own = os.getpid()

    def close(self):
        self._display.close()

    def _pid(self, window):
        prop = window.get_full_property(
            self._pid_atom, self._X.AnyPropertyType
        )
        return prop.value[0] if prop else None

    def _client(self, window, depth=2):
        """The app's window in a frame: the one with WM_STATE."""
        if window.get_full_property(self._wm_state, self._X.AnyPropertyType):
            return window
        if depth == 0:
            return None
        for child in window.query_tree().children:
            client = self._client(child, depth - 1)
            if client is not None:
                return client
        return None

    def _rect(self, window):
        geometry = window.get_geometry()
        origin = self._root.translate_coords(window, 0, 0)
        return (origin.x, origin.y, geometry.width, geometry.height)

    def top_at(self, point, own=()):
        """The _Top at `point` (None: can't tell), skipping the mouse's
        own windows (`own`: their X ids, or by process)."""
        X = self._X
        try:
            for window in reversed(self._root.query_tree().children):
                attributes = window.get_attributes()
                if (
                    attributes.map_state != X.IsViewable
                    or attributes.win_class == X.InputOnly
                ):
                    continue
                if not _contains(self._rect(window), point):
                    continue
                client = self._client(window)
                ids = {window.id, client.id if client else None}
                if ids & set(own):
                    continue
                if client is None:
                    pid = self._pid(window)
                    if pid is None or pid == self._own:
                        continue  # e.g. the window manager's own
                    if attributes.override_redirect:
                        return _Top("popup", pid, self._rect(window))
                    # No window manager (none sets WM_STATE): it's the app's
                    return _Top("client", pid, self._rect(window))
                pid = self._pid(client)
                if pid == self._own:
                    continue
                rect = self._rect(client)
                if not _contains(rect, point):
                    return _Top("frame", pid, rect)
                return _Top("client", pid, rect)
        except Exception:
            logger.debug("Can't read the window stack", exc_info=True)
            return None
        return None


def _x_stack():
    if not os.environ.get("DISPLAY"):
        return None
    try:
        return _XStack()
    except Exception:
        return None
