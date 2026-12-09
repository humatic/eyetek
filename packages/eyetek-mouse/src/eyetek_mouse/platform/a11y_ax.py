"""
macOS: the controls near a point, from the AX API (pyobjc's HIServices),
with the Accessibility permission the pointer needs anyway.

Coordinates are global points from the main display's top-left, as Qt's
are on macOS. Queries run on a thread of their own: AX calls wait on the
app asked, and a hit on the mouse's own window is answered by its main
thread.
"""

import os
import time

from .a11y import ThreadedFinder, probe, samples
from .base import BackendError

AX_SUCCESS = 0
AX_CANNOT_COMPLETE = -25204  # the app is busy or hung
AX_API_DISABLED = -25211  # no Accessibility permission
AXVALUE_POINT, AXVALUE_SIZE = 1, 2
MESSAGING_TIMEOUT_S = 0.1  # per AX call, for every call this process makes
HUNG_APP_PAUSE_S = 2.0  # an app that timed out isn't asked again for this
MAX_PARENT_STEPS = 10

ROLES = {
    "AXButton": "button",
    "AXPopUpButton": "button",
    "AXMenuButton": "button",
    "AXDisclosureTriangle": "button",
    "AXIncrementor": "button",
    "AXColorWell": "button",
    "AXLink": "link",
    "AXCheckBox": "check box",
    "AXRadioButton": "radio button",  # tabs too, in an AXTabGroup
    "AXMenuItem": "menu item",
    "AXMenuBarItem": "menu item",
    "AXTextField": "text",
    "AXTextArea": "text",
    "AXComboBox": "combo box",
    "AXSlider": "slider",
    "AXCell": "cell",
    "AXRow": "list item",
    "AXDockItem": "icon",
    "AXDateField": "text",
    "AXTimeField": "text",
}
# Clickable only when they offer AXPress (e.g. a web page's clickable div)
PRESSABLE = {"AXGroup", "AXImage", "AXStaticText"}
# The walk up from a hit stops at these
CONTAINERS = {
    "AXApplication",
    "AXSystemWide",
    "AXWindow",
    "AXSheet",
    "AXDrawer",
    "AXWebArea",
    "AXScrollArea",
    "AXSplitGroup",
    "AXToolbar",
    "AXMenuBar",
    "AXMenu",
    "AXTabGroup",
    "AXTable",
    "AXOutline",
    "AXList",
    "AXBrowser",
    "AXPopover",
}
ATTRIBUTES = ("AXRole", "AXEnabled", "AXPosition", "AXSize", "AXParent")


class AxFinder(ThreadedFinder):
    name = "Accessibility (AX)"

    def _setup(self):
        try:
            import HIServices as ax
            import objc
            import Quartz
            from CoreFoundation import CFGetTypeID
        except ImportError as e:
            raise BackendError(f"pyobjc's HIServices isn't installed ({e})")
        if not ax.AXIsProcessTrusted():
            raise BackendError("no Accessibility permission")
        self._objc = objc
        self._ax, self._quartz, self._type_id = ax, Quartz, CFGetTypeID
        self._value_type = ax.AXValueGetTypeID()
        self._system = ax.AXUIElementCreateSystemWide()
        ax.AXUIElementSetMessagingTimeout(self._system, MESSAGING_TIMEOUT_S)
        self._hung = {}  # pid -> until when it isn't asked

    def _context(self):
        # This thread has no autorelease pool of its own: one per query, or
        # pyobjc's proxies would pile up until the mouse quits
        return self._objc.autorelease_pool()

    def _query(self, center, radius, deadline, found):
        seen = set()
        for point in samples(center, radius):
            if time.monotonic() > deadline:
                return False
            if any(_inside(rect, point) for rect, _, _ in found):
                continue
            err, element = self._element_at(point)
            if err in (AX_CANNOT_COMPLETE, AX_API_DISABLED):
                return False
            if element is None:
                continue
            control = self._clickable(element, deadline)
            if control is not None:
                rect, kind, name, pid = control
                if (pid, rect, kind) not in seen:
                    seen.add((pid, rect, kind))
                    found.append((rect, kind, name))
        return True

    # --- AX -----------------------------------------------------------------

    def _pid(self, element):
        err, pid = self._ax.AXUIElementGetPid(element, None)
        return int(pid) if err == AX_SUCCESS else -1

    def _element_at(self, point):
        """(AXError, the deepest element at a point, not the mouse's)."""
        ax, now = self._ax, time.monotonic()
        x, y = float(point[0]), float(point[1])
        err, element = ax.AXUIElementCopyElementAtPosition(
            self._system, x, y, None
        )
        if err == AX_SUCCESS and element is not None:
            if self._pid(element) != os.getpid():
                return AX_SUCCESS, element
        elif err == AX_API_DISABLED:
            return err, None
        # Ours, or none: ask the app whose window is under ours
        pid = self._window_owner_at(x, y)
        if pid < 0 or self._hung.get(pid, 0) > now:
            return AX_CANNOT_COMPLETE if pid >= 0 else err, None
        err, element = ax.AXUIElementCopyElementAtPosition(
            ax.AXUIElementCreateApplication(pid), x, y, None
        )
        if err == AX_CANNOT_COMPLETE:
            self._hung[pid] = now + HUNG_APP_PAUSE_S
        return err, element if err == AX_SUCCESS else None

    def _window_owner_at(self, x, y):
        """The process of the frontmost window at a point, not ours."""
        q = self._quartz
        infos = q.CGWindowListCopyWindowInfo(
            q.kCGWindowListOptionOnScreenOnly
            | q.kCGWindowListExcludeDesktopElements,
            q.kCGNullWindowID,
        )
        own = os.getpid()
        for info in infos or ():  # front to back
            pid = int(info.get(q.kCGWindowOwnerPID, -1))
            if pid == own or float(info.get(q.kCGWindowAlpha, 1.0)) <= 0:
                continue
            ok, r = q.CGRectMakeWithDictionaryRepresentation(
                info.get(q.kCGWindowBounds), None
            )
            if ok and _inside(
                (r.origin.x, r.origin.y, r.size.width, r.size.height), (x, y)
            ):
                return pid
        return -1

    def _read(self, element):
        err, values = self._ax.AXUIElementCopyMultipleAttributeValues(
            element, list(ATTRIBUTES), 0, None
        )
        if err != AX_SUCCESS or values is None:
            return None
        return {n: self._unpack(v) for n, v in zip(ATTRIBUTES, values)}

    def _unpack(self, value):
        """AXValues to CGPoint/CGSize; failed attributes to None."""
        if value is None:
            return None
        try:
            is_value = self._type_id(value) == self._value_type
        except Exception:
            return value
        if not is_value:
            return value
        kind = self._ax.AXValueGetType(value)
        if kind not in (AXVALUE_POINT, AXVALUE_SIZE):
            return None
        ok, struct = self._ax.AXValueGetValue(value, kind, None)
        return struct if ok else None

    def _presses(self, element):
        err, names = self._ax.AXUIElementCopyActionNames(element, None)
        return err == AX_SUCCESS and names is not None and "AXPress" in names

    def _clickable(self, element, deadline):
        """(rect, kind, name, pid) of the control at or above a hit."""
        for _ in range(MAX_PARENT_STEPS):
            if time.monotonic() > deadline:
                return None
            values = self._read(element)
            if values is None:
                return None
            role = str(values.get("AXRole") or "")
            kind = ROLES.get(role)
            if kind is None and role in PRESSABLE and self._presses(element):
                kind = "control"
            if kind is not None:
                if values.get("AXEnabled") is False:
                    return None
                pos, size = values.get("AXPosition"), values.get("AXSize")
                if pos is None or size is None:
                    return None
                if size.width <= 0 or size.height <= 0:
                    return None
                rect = (pos.x, pos.y, size.width, size.height)
                return rect, kind, self._title(element), self._pid(element)
            if role in CONTAINERS or values.get("AXParent") is None:
                return None
            element = values["AXParent"]
        return None

    def _title(self, element):
        err, title = self._ax.AXUIElementCopyAttributeValue(
            element, "AXTitle", None
        )
        return str(title) if err == AX_SUCCESS and title else ""

    @classmethod
    def check(cls):
        try:
            import HIServices
        except ImportError as e:
            return False, f"pyobjc's HIServices isn't installed ({e})"
        if not HIServices.AXIsProcessTrusted():
            return False, "no Accessibility permission (see Pointer)"
        return probe(cls.__module__, cls.__name__)


def _inside(rect, point):
    x, y, w, h = rect
    return x <= point[0] < x + w and y <= point[1] < y + h
