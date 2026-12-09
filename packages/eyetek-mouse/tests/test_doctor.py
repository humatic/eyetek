import io

from types import SimpleNamespace

from eyetek_client import EyetekError, models

from eyetek_mouse import __version__, doctor
from eyetek_mouse.core.screen import Monitor
from eyetek_mouse.doctor import (
    FAIL,
    OK,
    WARN,
    Check,
    check_display,
    check_server,
    report,
)

MAIN = Monitor("DP-1", 0, 0, 1920, 1080, primary=True)


def test_report():
    out = io.StringIO()
    checks = [Check("A", OK, "fine"), Check("Longer", WARN, "hmm")]
    assert report(checks, out) == 0
    text = out.getvalue()
    assert " ✓ A       fine" in text and "Ready, with 1 warning(s)." in text
    out = io.StringIO()
    assert report(checks + [Check("B", FAIL, "no")], out) == 1
    assert "1 problem(s) to fix" in out.getvalue()


def test_display_checks():
    checks = check_display([MAIN], None, (True, "xcb"))
    assert [c.status for c in checks] == [OK, OK, OK]
    checks = check_display([MAIN], "HDMI-1", (False, "wayland"))
    assert [c.status for c in checks] == [OK, WARN, WARN]
    assert "no monitor named 'HDMI-1'" in checks[1].detail
    side = Monitor("HDMI-1", 1920, 0, 1280, 1024)
    checks = check_display([MAIN, side], None, (True, "xcb"))
    assert checks[1].detail == "DP-1; the circle goes onto the others"
    assert check_display([], None, (True, "xcb"))[0].status == FAIL


def test_report_without_unicode():
    # E.g. redirected to a file on Windows, in its ANSI code page
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252")
    checks = [Check("A", OK, "fine"), Check("B", FAIL, "Mouse → Screen")]
    assert report(checks, out) == 1
    out.flush()
    text = raw.getvalue().decode("cp1252")
    assert " ok A  fine" in text and " X  B  Mouse ? Screen" in text


# --- Qt ---------------------------------------------------------------------

ABORTING_QT = (
    "import os, sys; "
    "sys.stderr.write('qt.qpa.xcb: could not connect to display \\n"
    "qt.qpa.plugin: From 6.5.0, xcb-cursor0 or libxcb-cursor0 is needed "
    "to load the Qt xcb platform plugin.\\n"
    "Available platform plugins are: xcb, offscreen.\\n'); "
    "sys.stderr.flush(); os._exit(134)"
)


# Qt without its library: it says so, and nothing about the display
MISSING_LIBRARY_QT = (
    "import os, sys; "
    "sys.stderr.write('qt.qpa.plugin: From 6.5.0, xcb-cursor0 or "
    "libxcb-cursor0 is needed to load the Qt xcb platform plugin.\\n'); "
    "sys.stderr.flush(); os._exit(134)"
)


def test_qt_that_aborts_is_a_failed_check(monkeypatch):
    # No display: Qt also names a library, which may well be installed
    monkeypatch.setattr(doctor, "QT_PROBE", ABORTING_QT)
    check = doctor.check_qt()
    assert check.name == "Display" and check.status == FAIL
    assert "could not connect to display" in check.detail

    monkeypatch.setattr(doctor, "QT_PROBE", MISSING_LIBRARY_QT)
    assert "libxcb-cursor0 is needed" in doctor.check_qt().detail

    monkeypatch.setattr(doctor, "QT_PROBE", "import time; time.sleep(30)")
    check = doctor.check_qt(timeout=0.5)
    assert check.status == FAIL and "didn't start" in check.detail

    monkeypatch.setattr(doctor, "QT_PROBE", "pass")
    assert doctor.check_qt() is None


def test_doctor_reports_without_qt(monkeypatch, capsys):
    class Unreachable(FakeClient):
        def info(self):
            raise EyetekError("Connection refused")

    monkeypatch.setattr("eyetek_client.Eyetek", Unreachable)
    monkeypatch.setattr(doctor, "check_backend", lambda name: [])
    monkeypatch.setattr(doctor, "_qt_running", lambda: False)
    monkeypatch.setattr(doctor, "QT_PROBE", ABORTING_QT)

    def no_qt(*args):
        raise AssertionError("Qt was used")

    monkeypatch.setattr("eyetek_mouse.app.qt_monitors", no_qt)
    assert doctor.run() == 1
    out = capsys.readouterr().out
    assert "Display" in out and "could not connect to display" in out
    assert "can't reach" in out and "Monitors" not in out


# --- The pointer ------------------------------------------------------------


class Ready:
    @classmethod
    def check(cls):
        return True, "ready"


class Missing:
    @classmethod
    def check(cls):
        return False, "no /dev/uinput"


def backends(monkeypatch, names, session=None):
    from eyetek_mouse.platform import select

    classes = dict(xtest=Ready, uinput=Missing)
    monkeypatch.setattr(select, "available_backends", lambda: names)
    monkeypatch.setattr(select, "backend_class", classes.get)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    if session:
        monkeypatch.setenv("XDG_SESSION_TYPE", session)
    else:
        monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)


def test_backend_checks(monkeypatch):
    backends(monkeypatch, ["xtest", "uinput"], "x11")
    assert [c.status for c in doctor.check_backend()] == [OK]
    backends(monkeypatch, ["uinput", "xtest"])
    assert [c.status for c in doctor.check_backend()] == [WARN, OK]
    backends(monkeypatch, ["uinput"])
    assert [c.status for c in doctor.check_backend()] == [FAIL]


def test_xtest_under_wayland_is_a_warning(monkeypatch):
    # It only reaches XWayland's windows
    backends(monkeypatch, ["uinput", "xtest"], "wayland")
    checks = doctor.check_backend()
    assert [c.status for c in checks] == [WARN, WARN]
    assert "only reaches X11 apps" in checks[1].detail
    backends(monkeypatch, ["xtest"], "wayland")
    assert doctor.check_backend("xtest")[0].status == WARN


# --- The server's setup -----------------------------------------------------


def gesture(name, trainable=True, components=()):
    return SimpleNamespace(
        name=name, trainable=trainable, components=list(components)
    )


class FakeClient:
    """An Eyetek with two cameras, each trained on some gestures."""

    url = "http://127.0.0.1:8080"

    def __init__(self, url=None, token=None, timeout=30):
        self.state = "stopped"
        self.error = None
        self.gesture_cameras = []
        self.gesture_specs = []  # the settings' gesture cameras
        self.trained = dict(cam1=["SMILE", "BROWS_UP", "BLINK_LEFT"])
        self.trained["cam2"] = ["PUCKER"]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def info(self):
        return SimpleNamespace(version=__version__)

    def settings(self):
        settings = dict(
            gestures=dict(
                enabled=True, gestures=None, cameras=self.gesture_specs
            ),
            tracking=dict(mode="default", cameras=[]),
            screen=dict(size_mm=[527, 296]),
            mouse={},  # the defaults
        )
        return SimpleNamespace(model_dump=lambda mode: settings)

    def meta(self):
        return SimpleNamespace(
            gestures=[
                gesture("PUCKER"),
                gesture("SMILE"),
                gesture("BROWS_UP"),
                gesture("BLINK_LEFT"),
                gesture("BLINK_EITHER", False, ["BLINK_LEFT", "BLINK_RIGHT"]),
            ]
        )

    def status(self):
        pipeline = SimpleNamespace(
            state=self.state,
            error=self.error,
            models=dict(cam2="calibration-1"),
            gesture_cameras=self.gesture_cameras,
        )
        return SimpleNamespace(
            pipeline=pipeline, profile=SimpleNamespace(name="Default")
        )

    def cameras(self):
        return [
            SimpleNamespace(camera_uid=uid, name=uid, path=None, index=i)
            for i, uid in enumerate(self.trained)
        ]

    def camera_gestures(self, uid):
        return SimpleNamespace(
            model=SimpleNamespace(gestures=self.trained[uid])
        )


def statuses(client):
    return {c.name: c.status for c in check_server(client)[0]}


def test_gestures_trained_on_any_camera_work():
    # As the server picks: no cameras named, so the first camera
    checks = statuses(FakeClient())
    assert checks["Left click: Pucker"] == FAIL  # only on the second
    assert checks["Double click: Smile"] == OK
    assert checks["Right click: Blink either"] == OK
    assert checks["Pause: Brows up"] == OK

    # Both named: trained on either is enough
    client = FakeClient()
    client.gesture_specs = ["cam1", "cam2"]
    assert statuses(client)["Left click: Pucker"] == OK

    # Running: the cameras it detects gestures on
    client = FakeClient()
    client.state, client.gesture_cameras = "running", ["cam2"]
    checks = statuses(client)
    assert checks["Left click: Pucker"] == OK
    assert checks["Double click: Smile"] == FAIL

    # Running, but detecting none (no gesture model): those it would use
    client = FakeClient()
    client.state = "running"
    checks = statuses(client)
    assert checks["Left click: Pucker"] == FAIL
    assert (
        "not trained"
        in {c.name: c for c in check_server(client)[0]}[
            "Left click: Pucker"
        ].detail
    )


def test_tracking_states():
    client = FakeClient()
    assert statuses(client)["Tracking"] == OK
    client.state, client.error = "error", "Camera 0 went away"
    checks = {c.name: c for c in check_server(client)[0]}
    assert checks["Tracking"].status == FAIL
    assert "Camera 0 went away" in checks["Tracking"].detail
    client.state = "starting"
    assert statuses(client)["Tracking"] == OK


def test_another_version_of_eyetek():
    class Older(FakeClient):
        def info(self):
            return SimpleNamespace(version="0.9.0")

        def settings(self):
            return models.Settings.model_validate({"version": 5})

    checks, settings = check_server(Older())
    assert settings is None
    assert [c.status for c in checks] == [FAIL]
    assert "doesn't work with Eyetek Mouse" in checks[0].detail


def test_unreadable_setup():
    class Refusing(FakeClient):
        def cameras(self):
            raise EyetekError("Unauthorized", 401)

    checks = {c.name: c for c in check_server(Refusing())[0]}
    assert checks["Setup"].status == FAIL


def test_targeting_checks(monkeypatch):
    from eyetek_mouse.core.config import MouseConfig
    from eyetek_mouse.doctor import check_targeting
    from eyetek_mouse.platform import a11y

    class Finder:
        name = "AT-SPI"
        publish = False

        @classmethod
        def check(cls):
            return True, "3 application(s) on the accessibility bus"

        @classmethod
        def apps_publish(cls):
            return cls.publish

    monkeypatch.setattr(a11y, "finder_class", lambda wayland: Finder)
    checks = check_targeting(MouseConfig(), "xcb")
    assert [(c.name, c.status) for c in checks] == [
        ("Controls (AT-SPI)", OK),
        ("Accessibility", WARN),
        ("Screen grab", OK),
    ]
    assert "toolkit-accessibility true" in checks[1].detail
    Finder.publish = True
    assert len(check_targeting(MouseConfig(), "xcb")) == 2

    monkeypatch.setattr(a11y, "finder_class", lambda wayland: "not here")
    checks = check_targeting(MouseConfig(), "wayland")
    assert [c.status for c in checks] == [WARN, WARN]
    off = MouseConfig(targeting="exact", zoom="never")
    assert [c.status for c in check_targeting(off, "xcb")] == [OK]
