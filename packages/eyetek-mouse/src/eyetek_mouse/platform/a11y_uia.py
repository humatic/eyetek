"""
Windows: the controls near a point, from UI Automation, through ctypes'
COM calls (vtable slots from UIAutomationClient.idl, as Wine's and
mingw-w64's agree).

Coordinates are physical pixels of the virtual screen: UI Automation
doesn't use logical ones, and Qt makes the process per-monitor DPI aware.
Queries run on a thread of their own in COM's multithreaded apartment, as
Microsoft advises for a client that may meet its own windows.
"""

import ctypes
import functools
import os
import time
import types
import uuid

from .a11y import ThreadedFinder, probe, samples

COINIT_MULTITHREADED = 0x0
CLSCTX_INPROC_SERVER = 0x1
VT_BOOL = 11

CLSID_CUIAUTOMATION8 = "e22ad333-b25f-460c-83d0-0581107395c9"  # Windows 8+
IID_IUIAUTOMATION2 = "34723aff-0c9d-49d0-9896-7ab52df8cd8a"
UIA_E_TIMEOUT = 0x80131505

# Vtable slots (IUnknown's QueryInterface, AddRef, Release are 0-2)
RELEASE = 2
ELEMENT_FROM_POINT_BUILD_CACHE = 11  # IUIAutomation
CONTROL_VIEW_WALKER = 14
CREATE_CACHE_REQUEST = 20
CREATE_TRUE_CONDITION = 21
PUT_CONNECTION_TIMEOUT = 61  # IUIAutomation2
PUT_TRANSACTION_TIMEOUT = 63
ADD_PROPERTY = 3  # IUIAutomationCacheRequest
PUT_TREE_FILTER = 9
PARENT_BUILD_CACHE = 9  # IUIAutomationTreeWalker.GetParentElementBuildCache
CACHED_PROPERTY_VALUE = 12  # IUIAutomationElement
CACHED_PROCESS_ID = 52
CACHED_CONTROL_TYPE = 53
CACHED_NAME = 55
CACHED_IS_ENABLED = 60
CACHED_IS_OFFSCREEN = 70
CACHED_BOUNDING_RECTANGLE = 75

# Properties read in one round trip per element
BOUNDING_RECTANGLE, PROCESS_ID, CONTROL_TYPE, NAME = 30001, 30002, 30003, 30005
IS_ENABLED, IS_OFFSCREEN = 30010, 30022
# Patterns that make any element clickable (web content often needs them)
ACTIONS = (30031, 30041, 30036, 30028)  # Invoke, Toggle, SelectionItem,
# ExpandCollapse
CACHED = (
    BOUNDING_RECTANGLE,
    PROCESS_ID,
    CONTROL_TYPE,
    NAME,
    IS_ENABLED,
    IS_OFFSCREEN,
) + ACTIONS

# Control types -> what they are
KINDS = {
    50000: "button",
    50031: "button",  # SplitButton
    50002: "check box",
    50003: "combo box",
    50004: "text",  # Edit
    50005: "link",
    50007: "list item",
    50011: "menu item",
    50013: "radio button",
    50015: "slider",
    50019: "tab",
    50024: "tree item",
    50029: "cell",  # DataItem
    50035: "header",  # HeaderItem
}
# Containers: never targets; the walk up from a hit stops at them (a
# Document is a whole page or file)
CONTAINERS = {
    50032,  # Window
    50033,  # Pane
    50030,  # Document
    50040,  # AppBar
    50037,  # TitleBar
    50010,  # MenuBar
    50021,  # ToolBar
    50018,  # Tab
    50008,  # List
    50023,  # Tree
    50036,  # Table
    50028,  # DataGrid
}
CONNECTION_TIMEOUT_MS = 250
TRANSACTION_TIMEOUT_MS = 500
MAX_PARENT_STEPS = 3


@functools.cache
def _api():
    from ctypes import wintypes as w

    P, HR = ctypes.c_void_p, ctypes.HRESULT
    PP = ctypes.POINTER(P)

    def com(slot, *argtypes, restype=HR):
        # Called as method(this, *args); a failing HRESULT raises OSError
        return ctypes.WINFUNCTYPE(restype, *argtypes)(slot, f"vtbl[{slot}]")

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", w.DWORD),
            ("Data2", w.WORD),
            ("Data3", w.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class VARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", ctypes.c_ushort),
            ("reserved", ctypes.c_ushort * 3),
            ("data", P * 2),
        ]

    ole32 = ctypes.OleDLL("ole32")
    ole32.CoInitializeEx.argtypes = (P, w.DWORD)
    ole32.CoCreateInstance.argtypes = (
        ctypes.POINTER(GUID),
        P,
        w.DWORD,
        ctypes.POINTER(GUID),
        PP,
    )
    uninitialize = ctypes.WinDLL("ole32").CoUninitialize
    uninitialize.argtypes, uninitialize.restype = (), None
    oleaut32 = ctypes.WinDLL("oleaut32")
    oleaut32.SysStringLen.argtypes = (P,)
    oleaut32.SysStringLen.restype = ctypes.c_uint
    oleaut32.SysFreeString.argtypes = (P,)
    oleaut32.SysFreeString.restype = None
    oleaut32.VariantClear.argtypes = (ctypes.POINTER(VARIANT),)
    oleaut32.VariantClear.restype = HR
    int_p, bool_p = ctypes.POINTER(ctypes.c_int), ctypes.POINTER(w.BOOL)
    return types.SimpleNamespace(
        w=w,
        VARIANT=VARIANT,
        guid=lambda text: GUID.from_buffer_copy(uuid.UUID(text).bytes_le),
        ole32=ole32,
        co_uninitialize=uninitialize,
        oleaut32=oleaut32,
        release=com(RELEASE, restype=ctypes.c_ulong),
        element_from_point=com(ELEMENT_FROM_POINT_BUILD_CACHE, w.POINT, P, PP),
        control_view_walker=com(CONTROL_VIEW_WALKER, PP),
        create_cache_request=com(CREATE_CACHE_REQUEST, PP),
        create_true_condition=com(CREATE_TRUE_CONDITION, PP),
        put_connection_timeout=com(PUT_CONNECTION_TIMEOUT, w.DWORD),
        put_transaction_timeout=com(PUT_TRANSACTION_TIMEOUT, w.DWORD),
        add_property=com(ADD_PROPERTY, ctypes.c_int),
        put_tree_filter=com(PUT_TREE_FILTER, P),
        parent=com(PARENT_BUILD_CACHE, P, P, PP),
        cached_value=com(
            CACHED_PROPERTY_VALUE, ctypes.c_int, ctypes.POINTER(VARIANT)
        ),
        process_id=com(CACHED_PROCESS_ID, int_p),
        control_type=com(CACHED_CONTROL_TYPE, int_p),
        name=com(CACHED_NAME, PP),
        is_enabled=com(CACHED_IS_ENABLED, bool_p),
        is_offscreen=com(CACHED_IS_OFFSCREEN, bool_p),
        rectangle=com(CACHED_BOUNDING_RECTANGLE, ctypes.POINTER(w.RECT)),
    )


def _hresult(error):
    return (getattr(error, "winerror", None) or 0) & 0xFFFFFFFF


class UiaFinder(ThreadedFinder):
    name = "UI Automation"

    def _setup(self):
        api = self._api = _api()
        api.ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        self._uia, self._walker, self._cache = (
            ctypes.c_void_p(),
            ctypes.c_void_p(),
            ctypes.c_void_p(),
        )
        byref = ctypes.byref
        api.ole32.CoCreateInstance(
            byref(api.guid(CLSID_CUIAUTOMATION8)),
            None,
            CLSCTX_INPROC_SERVER,
            byref(api.guid(IID_IUIAUTOMATION2)),
            byref(self._uia),
        )
        # A hung app fails a call after this long, not UIA's 2 s and 20 s
        api.put_connection_timeout(self._uia, CONNECTION_TIMEOUT_MS)
        api.put_transaction_timeout(self._uia, TRANSACTION_TIMEOUT_MS)
        api.control_view_walker(self._uia, byref(self._walker))
        api.create_cache_request(self._uia, byref(self._cache))
        condition = ctypes.c_void_p()  # whatever is at the point
        api.create_true_condition(self._uia, byref(condition))
        try:
            api.put_tree_filter(self._cache, condition)
        finally:
            api.release(condition)
        for prop in CACHED:
            api.add_property(self._cache, prop)

    def _teardown(self):
        api = getattr(self, "_api", None)
        if api is None:
            return
        for pointer in (self._cache, self._walker, self._uia):
            if pointer.value:
                api.release(pointer)
        api.co_uninitialize()

    def _query(self, center, radius, deadline, found):
        seen = set()
        own = os.getpid()
        for point in samples(center, radius):
            if time.monotonic() > deadline:
                return False
            if any(_inside(rect, point) for rect, _, _ in found):
                continue
            try:
                hit = self._clickable_at(point, deadline)
            except OSError as e:
                if _hresult(e) == UIA_E_TIMEOUT:
                    return False  # the app under the point is hung
                continue  # e.g. the element went away: the next point
            if hit is None:
                continue
            rect, kind, name, pid = hit
            if pid != own and (pid, rect, kind, name) not in seen:
                seen.add((pid, rect, kind, name))
                found.append((rect, kind, name))
        return True

    def _clickable_at(self, point, deadline):
        """(rect, kind, name, pid) of the control at a point, or None."""
        api, byref = self._api, ctypes.byref
        element = ctypes.c_void_p()
        api.element_from_point(
            self._uia,
            api.w.POINT(round(point[0]), round(point[1])),
            self._cache,
            byref(element),
        )
        try:
            for _ in range(MAX_PARENT_STEPS + 1):
                if not element.value:
                    return None
                control_type = self._int(api.control_type, element)
                if control_type in CONTAINERS:
                    return None
                kind = KINDS.get(control_type)
                if kind is None and any(
                    self._bool_value(element, p) for p in ACTIONS
                ):
                    kind = "control"
                if kind is not None:
                    return self._describe(element, kind)
                if time.monotonic() > deadline:
                    return None
                parent = ctypes.c_void_p()
                api.parent(self._walker, element, self._cache, byref(parent))
                api.release(element)
                element = parent
            return None
        finally:
            if element.value:
                api.release(element)

    def _describe(self, element, kind):
        api = self._api
        if not self._bool(api.is_enabled, element):
            return None
        if self._bool(api.is_offscreen, element):
            return None
        rect = api.w.RECT()
        api.rectangle(element, ctypes.byref(rect))
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return None
        name = ctypes.c_void_p()
        api.name(element, ctypes.byref(name))
        try:
            text = (
                ctypes.wstring_at(name.value, api.oleaut32.SysStringLen(name))
                if name.value
                else ""
            )
        finally:
            api.oleaut32.SysFreeString(name)
        pid = self._int(api.process_id, element)
        return (rect.left, rect.top, width, height), kind, text, pid

    def _int(self, getter, element):
        value = ctypes.c_int()
        getter(element, ctypes.byref(value))
        return value.value

    def _bool(self, getter, element):
        value = self._api.w.BOOL()
        getter(element, ctypes.byref(value))
        return bool(value.value)

    def _bool_value(self, element, prop):
        api = self._api
        variant = api.VARIANT()
        api.cached_value(element, prop, ctypes.byref(variant))
        try:
            # VARIANT_BOOL: true is -1
            return (
                variant.vt == VT_BOOL
                and ctypes.c_short.from_buffer(variant, 8).value != 0
            )
        finally:
            api.oleaut32.VariantClear(ctypes.byref(variant))

    @classmethod
    def check(cls):
        return probe(cls.__module__, cls.__name__)


def _inside(rect, point):
    x, y, w, h = rect
    return x <= point[0] < x + w and y <= point[1] < y + h
