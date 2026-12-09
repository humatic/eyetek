"""Pointer backends: their arithmetic, and choosing one."""

import ctypes
import logging
import os
import struct
import sys

from types import SimpleNamespace

import pytest

from eyetek_mouse.core.screen import Monitor
from eyetek_mouse.platform import select
from eyetek_mouse.platform.base import (
    BackendError,
    MotionWatch,
    native_rect,
    to_native,
)
from eyetek_mouse.platform.fake import RecordingBackend

# As Qt reports them: a screen's origin in native pixels, its size scaled
LEFT = Monitor("DP-1", 0, 0, 1920, 1080, primary=True)
RIGHT = Monitor("HDMI-1", 1920, 0, 1280, 720, scale=1.5)

linux_only = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="uinput is Linux's"
)


def test_native_coordinates():
    assert native_rect(LEFT) == (0, 0, 1920, 1080)
    assert native_rect(RIGHT) == (1920, 0, 1920, 1080)  # size scaled
    assert to_native(RIGHT, 640, 360) == (2880, 540)
    rects = {"HDMI-1": (1920, 0, 2560, 1440)}  # as the system says
    assert to_native(RIGHT, 640, 360, rects) == (3200, 720)


def test_native_rect_by_origin_then_name():
    # Windows names monitors \\.\DISPLAYn; Qt 6 by their friendly names
    rects = {
        r"\\.\DISPLAY1": (0, 0, 3840, 2160),
        r"\\.\DISPLAY2": (3840, 0, 1920, 1080),
    }
    dell = Monitor("DELL U2720Q", 0, 0, 1920, 1080, scale=2.0)
    pnp = Monitor("Generic PnP Monitor", 3840, 0, 1920, 1080)
    assert native_rect(dell, rects) == (0, 0, 3840, 2160)
    assert to_native(pnp, 960, 540, rects) == (4800, 540)

    # The origin wins over the name; the name, when no origin matches
    assert native_rect(
        RIGHT, {"HDMI-1": (0, 0, 1, 1), "X": (1920, 0, 2, 2)}
    ) == (1920, 0, 2, 2)
    assert native_rect(RIGHT, {"HDMI-1": (5, 5, 3, 3)}) == (5, 5, 3, 3)
    # Mirrored monitors share an origin: then by name
    mirrored = {"A": (1920, 0, 2, 2), "HDMI-1": (1920, 0, 3, 3)}
    assert native_rect(RIGHT, mirrored) == (1920, 0, 3, 3)
    # Neither: from Qt's geometry
    assert native_rect(RIGHT, {"X": (7, 7, 7, 7)}) == (1920, 0, 1920, 1080)


def test_motion_watch():
    watch = MotionWatch()
    assert not watch.check((10, 10))  # the first look sets the baseline
    assert not watch.check((11, 10))  # within the tolerance
    watch.moved_to((500, 500))
    assert not watch.check((500, 501))
    assert watch.check((520, 500))


def test_recording_backend():
    backend = RecordingBackend()
    backend.move(LEFT, 10.4, 20.6)
    backend.click("left", 2)
    backend.scroll(-3)
    backend.set_monitors([LEFT])  # every backend takes it
    assert backend.calls == [
        ("move", "DP-1", 10, 21),
        ("click", "left", 2),
        ("scroll", -3),
    ]


def test_choosing_a_backend(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert select.available_backends() == ["xtest", "uinput"]
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    assert select.available_backends() == ["uinput"]  # XTest by name only
    monkeypatch.delenv("XDG_SESSION_TYPE")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert select.available_backends() == ["uinput"]
    monkeypatch.setattr(sys, "platform", "win32")
    assert select.available_backends() == ["win32"]
    monkeypatch.setattr(sys, "platform", "darwin")
    assert select.available_backends() == ["macos"]
    with pytest.raises(select.BackendError, match="Unknown"):
        select.create("nope")


def test_wayland_reports_why_uinput_failed(monkeypatch, caplog):
    made = []

    class Uinput:
        def __init__(self, monitors=(), wayland=None):
            raise BackendError("Can't open /dev/uinput: Permission denied")

    class XTest:
        name = "xtest"

        def __init__(self):
            made.append(self)

    classes = {"uinput": Uinput, "xtest": XTest}
    monkeypatch.setattr(select, "_class", classes.__getitem__)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")

    with pytest.raises(BackendError) as error:
        select.create("auto", monitors=[LEFT])
    assert "uinput: Can't open /dev/uinput: Permission denied" in str(
        error.value
    )
    assert "--backend xtest" in str(error.value)
    assert not made  # XWayland's XTest isn't a quiet fallback

    with caplog.at_level(logging.WARNING):
        backend = select.create("xtest")
    assert made == [backend]
    assert "only over X11 apps" in caplog.text


class FakeX:
    """RandR's monitors, as python-xlib gives them."""

    def __init__(self, monitors):
        self.monitors = monitors  # name -> (x, y, width, height)

    def xrandr_get_monitors(self, is_active=True):
        return SimpleNamespace(
            monitors=[
                SimpleNamespace(
                    name=name, x=x, y=y, width_in_pixels=w, height_in_pixels=h
                )
                for name, (x, y, w, h) in self.monitors.items()
            ]
        )

    def get_atom_name(self, atom):
        return atom


def test_xtest_reads_the_monitors_again():
    from eyetek_mouse.platform.xtest import XTestBackend

    x = FakeX({"DP-1": (0, 0, 1920, 1080), "HDMI-1": (1920, 0, 1920, 1080)})
    backend = object.__new__(XTestBackend)
    backend._display = backend._root = x
    backend.set_monitors([])
    hdmi = Monitor("HDMI-1", 1920, 0, 1920, 1080)
    assert to_native(hdmi, 10, 10, backend._rects) == (1930, 10)

    # HDMI-1 moves to the left of DP-1
    x.monitors = {"HDMI-1": (0, 0, 1920, 1080), "DP-1": (1920, 0, 1920, 1080)}
    backend.set_monitors([])
    hdmi = Monitor("HDMI-1", 0, 0, 1920, 1080)
    assert to_native(hdmi, 10, 10, backend._rects) == (10, 10)


def test_windows_reads_the_monitors_again(monkeypatch):
    from eyetek_mouse.platform.win32 import WindowsBackend

    layouts = iter([{"A": (0, 0, 10, 10)}, {"A": (5, 0, 10, 10)}])
    backend = object.__new__(WindowsBackend)
    monkeypatch.setattr(backend, "_monitor_rects", lambda: next(layouts))
    backend.set_monitors([])
    assert backend._rects == {"A": (0, 0, 10, 10)}
    backend.set_monitors([])
    assert backend._rects == {"A": (5, 0, 10, 10)}


def test_sendinput_failure(monkeypatch):
    from eyetek_mouse.platform import win32

    class User32:
        def SendInput(self, count, inputs, size):  # noqa: N802
            return 0  # the secure desktop is up

    backend = object.__new__(win32.WindowsBackend)
    (
        backend._wintypes,
        backend._INPUT,
        backend._MOUSEINPUT,
        backend._MONITORINFOEXW,
    ) = win32._structs()
    backend._user32 = User32()
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    with pytest.raises(BackendError, match=r"error 5\): the lock screen"):
        backend.press("left")
    # UIPI's blocking never shows here; check() says it instead
    assert "administrator" not in str(win32.send_failed(5))
    monkeypatch.setattr(sys, "platform", "win32")
    assert "administrator" in win32.WindowsBackend.check()[1]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' structures")
def test_windows_structures():
    from eyetek_mouse.platform import win32

    _, INPUT, _, MONITORINFOEXW = win32._structs()
    assert ctypes.sizeof(INPUT) == (40 if struct.calcsize("P") == 8 else 28)
    assert ctypes.sizeof(MONITORINFOEXW) == 104


class FakeQuartz:
    """Enough of pyobjc's Quartz to make a MacBackend."""

    def __init__(self, permitted):
        self.permitted = permitted
        self.requested = 0

    def CGPreflightPostEventAccess(self):  # noqa: N802
        return self.permitted

    def CGRequestPostEventAccess(self):  # noqa: N802
        self.requested += 1
        return False

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args: SimpleNamespace(x=0.0, y=0.0)


def test_macos_asks_for_the_permission(monkeypatch):
    from eyetek_mouse.platform.macos import MacBackend

    monkeypatch.setattr(sys, "platform", "darwin")
    quartz = FakeQuartz(permitted=False)
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    with pytest.raises(BackendError, match="Accessibility"):
        MacBackend()
    assert quartz.requested == 1  # the system's prompt
    ok, detail = MacBackend.check()
    assert not ok and "Accessibility" in detail
    quartz.permitted = True
    assert MacBackend().name == "macos"
    assert MacBackend.check()[0]


@pytest.fixture
def uinput_device(tmp_path, monkeypatch):
    """
    Makes UinputBackends that write into a pipe instead of /dev/uinput;
    yields (make, events), where events() gives what they wrote:
    (raw bytes, [(type, code, value), ...]).
    """
    from eyetek_mouse.platform import uinput

    ioctls = []
    monkeypatch.setattr(
        uinput, "ioctl", lambda fd, request, arg=0: ioctls.append(request)
    )
    monkeypatch.setattr(uinput, "SETTLE_S", 0)
    path = tmp_path / "uinput"
    os.mkfifo(path)
    read = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    made = []

    def make(**options):
        backend = uinput.UinputBackend(path=str(path), **options)
        made.append(backend)
        return backend

    def events():
        try:
            data = os.read(read, 65536)
        except BlockingIOError:
            data = b""
        size = uinput.EVENT.size
        return data, [
            uinput.EVENT.unpack_from(data, i)[2:]
            for i in range(0, len(data), size)
        ]

    make.ioctls = ioctls
    yield make, events
    for backend in made:
        backend.close()
    os.close(read)


@linux_only
def test_uinput_events(uinput_device):
    from eyetek_mouse.platform import uinput

    # The kernel's numbers (linux/uinput.h), with the generic _IOC layout
    assert uinput.UI_DEV_SETUP == 0x405C5503
    assert uinput.UI_ABS_SETUP == 0x401C5504
    assert uinput.UI_SET_EVBIT == 0x40045564
    assert uinput.UI_DEV_CREATE == 0x5501
    assert uinput.SETUP.size == 92 and uinput.ABS_SETUP.size == 28
    # struct input_event: a timeval (two longs), then 8 bytes
    long_size = struct.calcsize("l")
    assert uinput.EVENT.size == (24 if long_size == 8 else 16)

    make, events = uinput_device
    backend = make(monitors=[LEFT, RIGHT], wayland=False)  # 3840 x 1080
    assert make.ioctls[-1] == uinput.UI_DEV_CREATE
    backend.move(LEFT, 1919.0, 539.5)
    backend.press("left")
    data, written = events()
    x = round(1919 * uinput.ABS_MAX / 3839)
    assert written == [
        (uinput.EV_ABS, uinput.ABS_X, x),
        (uinput.EV_ABS, uinput.ABS_Y, round(539.5 * 65535 / 1079)),
        (uinput.EV_SYN, uinput.SYN_REPORT, 0),
        (uinput.EV_KEY, uinput.BTN_LEFT, 1),
        (uinput.EV_SYN, uinput.SYN_REPORT, 0),
    ]
    # The first record's bytes, as the kernel reads them
    timeval = 2 * long_size
    assert data[:timeval] == bytes(timeval)
    assert data[timeval : timeval + 8] == struct.pack(
        "HHi", uinput.EV_ABS, uinput.ABS_X, x
    )


def _abs(written):
    return [
        (code, value)
        for kind, code, value in written
        if kind == 3  # EV_ABS
    ]


@linux_only
def test_uinput_mixed_scales(uinput_device, monkeypatch):
    from eyetek_mouse.platform.uinput import ABS_MAX, ABS_X, ABS_Y

    make, events = uinput_device

    def scaled(v, size):
        return round(v * ABS_MAX / (size - 1))

    # A 4K monitor at 200% beside a 1080p one at 100%. A Wayland compositor
    # maps the device onto its logical layout, 3840 x 1080, which is Qt's
    # geometry there
    hidpi = Monitor("eDP-1", 0, 0, 1920, 1080, scale=2.0)
    beside = Monitor("DP-1", 1920, 0, 1920, 1080)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")  # by default from it
    backend = make(monitors=[hidpi, beside])
    backend.move(hidpi, 960, 540)
    backend.move(beside, 960, 540)
    y = scaled(540, 1080)
    assert _abs(events()[1]) == [
        (ABS_X, scaled(960, 3840)),
        (ABS_Y, y),
        (ABS_X, scaled(2880, 3840)),
        (ABS_Y, y),
    ]

    # X11 maps it onto the root window, in native pixels: 5760 x 2160, and
    # Qt keeps the second monitor's origin native
    beside = Monitor("DP-1", 3840, 0, 1920, 1080)
    backend = make(monitors=[hidpi, beside], wayland=False)
    backend.move(hidpi, 960, 540)
    backend.move(beside, 960, 540)
    assert _abs(events()[1]) == [
        (ABS_X, scaled(1920, 5760)),
        (ABS_Y, scaled(1080, 2160)),
        (ABS_X, scaled(4800, 5760)),
        (ABS_Y, scaled(540, 2160)),
    ]

    # Monitors rearranged
    backend.set_monitors([Monitor("DP-1", 0, 0, 1920, 1080)])
    backend.move(Monitor("DP-1", 0, 0, 1920, 1080), 1919, 0)
    assert _abs(events()[1]) == [(ABS_X, ABS_MAX), (ABS_Y, 0)]


@linux_only
def test_uinput_asserts_the_same_position_again(uinput_device):
    from eyetek_mouse.platform.uinput import ABS_X, ABS_Y, EV_ABS, EV_SYN

    make, events = uinput_device
    backend = make(monitors=[LEFT], wayland=False)
    backend.move(LEFT, 960, 540)
    first = events()[1]
    # Again (e.g. after a real mouse moved the pointer): the kernel would
    # drop values equal to the last ones, so a frame one unit off first
    backend.move(LEFT, 960, 540)
    again = events()[1]
    (_, ax), (_, ay) = _abs(first)
    assert again == [
        (EV_ABS, ABS_X, ax + 1),
        (EV_SYN, 0, 0),
        (EV_ABS, ABS_X, ax),
        (EV_ABS, ABS_Y, ay),
        (EV_SYN, 0, 0),
    ]
    # The device starts at (0, 0) too; at the range's end, one unit back
    backend.move(LEFT, 0, 0)
    assert _abs(events()[1]) == [(ABS_X, 0), (ABS_Y, 0)]
    backend.move(LEFT, 0, 0)
    assert _abs(events()[1]) == [(ABS_X, 1), (ABS_X, 0), (ABS_Y, 0)]
    backend.move(LEFT, 1919, 1079)
    backend.move(LEFT, 1919, 1079)
    assert _abs(events()[1])[-3:] == [
        (ABS_X, 65534),
        (ABS_X, 65535),
        (ABS_Y, 65535),
    ]
    fresh = make(monitors=[LEFT], wayland=False)
    fresh.move(LEFT, 0, 0)  # where a new device already is
    assert _abs(events()[1]) == [(ABS_X, 1), (ABS_X, 0), (ABS_Y, 0)]


@linux_only
def test_uinput_reports_what_it_needs(tmp_path):
    from eyetek_mouse.platform import uinput

    with pytest.raises(BackendError, match="Can't open.*load the uinput"):
        uinput.UinputBackend(path=str(tmp_path / "missing"))
    if os.geteuid() != 0:
        locked = tmp_path / "locked"
        locked.touch(mode=0o400)
        with pytest.raises(BackendError, match="Permission.*udev rule"):
            uinput.UinputBackend(path=str(locked))
    ok, detail = uinput.UinputBackend.check()
    assert isinstance(ok, bool) and "/dev/uinput" in detail
