"""
`eyetek-mouse doctor`: whether the mouse can work here, and with this
Eyetek's setup: a way to move the pointer, a display for the overlay, the
server, a calibration, the screen's size, and the gestures it's bound to.
"""

import os
import platform
import re
import subprocess
import sys

from dataclasses import dataclass

from pydantic import ValidationError

from eyetek_client import EyetekError

from . import __version__
from .core.config import MouseConfig, gesture_label
from .core.screen import choose_monitor


OK, WARN, FAIL = "ok", "warn", "fail"
MARKS = {OK: "✓", WARN: "!", FAIL: "✗"}
# For output that can't show those, e.g. redirected to a file on Windows
ASCII_MARKS = {OK: "ok", WARN: "!", FAIL: "X"}

# Qt aborts the process when it can't open the display, so it's tried in
# another one first
QT_PROBE = "from PySide6.QtWidgets import QApplication; QApplication([])"
QT_PROBE_TIMEOUT_S = 30


@dataclass
class Check:
    name: str
    status: str
    detail: str


def _session():
    """The Linux desktop session's type ("x11", "wayland"), if known."""
    return os.environ.get("XDG_SESSION_TYPE") or (
        "wayland" if os.environ.get("WAYLAND_DISPLAY") else None
    )


def check_system():
    session = _session()
    where = platform.platform()
    if session:
        where += f", {session} session"
    return [
        Check(
            "Eyetek Mouse",
            OK,
            f"{__version__}, Python {platform.python_version()}",
        ),
        Check("System", OK, where),
    ]


def check_backend(name="auto"):
    from .platform.select import available_backends, backend_class

    names = available_backends() if name == "auto" else [name]
    if not names:
        return [
            Check(
                "Pointer",
                FAIL,
                f"no way to move the pointer on {sys.platform}",
            )
        ]
    checks = []
    for n in names:
        ok, detail = backend_class(n).check()
        checks.append(Check(f"Pointer ({n})", OK if ok else WARN, detail))
        if ok:
            if n == "xtest" and _session() == "wayland":
                checks[-1].status = WARN
                checks[-1].detail += (
                    "; under Wayland, XTest only reaches X11 apps "
                    "(XWayland): use uinput (see the README)"
                )
            return checks
    checks[0].status = FAIL
    return checks


def _qt_failure(stderr):
    """The line of Qt's output that says why it couldn't start."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    # Qt names a library it needs whenever its plugin fails, so a missing
    # display comes first
    for test in (
        lambda line: "could not connect to display" in line,
        lambda line: "needed" in line,  # e.g. libxcb-cursor0
    ):
        for line in lines:
            if test(line):
                return line
    qt = [line for line in lines if line.startswith("qt.")]
    return (qt or lines or [None])[-1]


def check_qt(timeout=QT_PROBE_TIMEOUT_S):
    """
    A FAIL "Display" check if Qt can't start here (no display, a missing
    library...), else None. Tried in another process: Qt aborts the one it
    fails in, which would lose the report.
    """
    try:
        result = subprocess.run(
            [sys.executable, "-c", QT_PROBE],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return Check("Display", FAIL, f"Qt didn't start in {timeout:g} s")
    if result.returncode == 0:
        return None
    why = _qt_failure(result.stderr) or f"exit code {result.returncode}"
    if (
        sys.platform.startswith("linux")
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
        and not os.environ.get("QT_QPA_PLATFORM")
    ):
        why = (
            "no display (neither DISPLAY nor WAYLAND_DISPLAY is set): run "
            f"it in the desktop session ({why})"
        )
    return Check("Display", FAIL, f"Qt can't start: {why}")


def check_display(monitors, monitor_name, overlay):
    """`overlay`: (supported, why) from the overlay."""
    if not monitors:
        return [Check("Monitors", FAIL, "none found")]
    checks = [Check("Monitors", OK, "; ".join(m.describe() for m in monitors))]
    monitor, found = choose_monitor(monitors, monitor_name)
    others = "" if len(monitors) == 1 else "; the circle goes onto the others"
    if found:
        checks.append(Check("Calibrated monitor", OK, monitor.name + others))
    else:
        checks.append(
            Check(
                "Calibrated monitor",
                WARN,
                f"no monitor named {monitor_name!r} (Mouse → Screen); "
                f"using {monitor.name}{others}",
            )
        )
    supported, why = overlay
    checks.append(Check("Overlay", OK if supported else WARN, why))
    return checks


# Turns on the accessibility switch on GNOME (KDE: in its settings)
PUBLISH_COMMAND = (
    "gsettings set org.gnome.desktop.interface toolkit-accessibility true"
)


def check_targeting(config, qt_platform):
    """Whether clicks can go to the likeliest control, and zoom, here."""
    if config.targeting == "exact" and config.zoom == "never":
        return [Check("Targeting", OK, "off: clicks land on the crosshair")]
    from .app import grabbable_desktop
    from .platform.a11y import finder_class

    checks = []
    desktop = grabbable_desktop(qt_platform)
    cls = finder_class(wayland=not desktop)
    if isinstance(cls, str):
        checks.append(Check("Controls", WARN, cls))
    else:
        ok, detail = cls.check()
        checks.append(
            Check(f"Controls ({cls.name})", OK if ok else WARN, detail)
        )
        publish = getattr(cls, "apps_publish", lambda: True)()
        if ok and publish is False:
            checks.append(
                Check(
                    "Accessibility",
                    WARN,
                    "off: GTK apps say where their controls are, but "
                    "browsers, Electron and Qt apps don't until it's on "
                    f"(`{PUBLISH_COMMAND}`, then restart them)",
                )
            )
    if not desktop:
        where = (
            "a Wayland session"
            if _session() == "wayland"
            else (f"Qt's {qt_platform} platform")
        )
        checks.append(
            Check(
                "Screen grab",
                WARN,
                f"not in {where}: no snapping from the screen's pixels, "
                "nor zoom",
            )
        )
    else:
        from .ui.capture import capture_allowed

        if capture_allowed(ask=True):
            checks.append(
                Check("Screen grab", OK, "for snapping and the zoom")
            )
        else:
            checks.append(
                Check(
                    "Screen grab",
                    WARN,
                    "no Screen Recording permission, so no snapping from "
                    "the screen's pixels, nor zoom: allow the app running "
                    "Eyetek Mouse (e.g. Terminal) in System Settings > "
                    "Privacy & Security > Screen Recording, then start it "
                    "again",
                )
            )
    return checks


def _trained_and_reported(client, meta, settings, gesture_uid):
    data = client.camera_gestures(gesture_uid)
    trained = list(data.model.gestures) if data.model else []
    available = [
        g.name
        for g in meta.gestures
        if (g.name in trained)
        or (not g.trainable and any(c in trained for c in g.components))
    ]
    chosen = settings["gestures"]["gestures"]
    reported = (
        available if chosen is None else [g for g in chosen if g in available]
    )
    return available, reported


def _release(version):
    """Major and minor, e.g. (0, 10) for 0.10.1.dev5+g1234abc."""
    parts = re.findall(r"\d+", version)[:2]
    return tuple(int(p) for p in parts)


def check_server(client):
    """
    The server, and its setup for the mouse (`client`: an Eyetek). Returns
    (checks, the settings as a dict, or None if they can't be read).
    """
    try:
        info = client.info()
    except Exception as e:
        return [Check("Eyetek", FAIL, f"can't reach {client.url}: {e}")], None
    eyetek = Check("Eyetek", OK, f"{info.version} at {client.url}")
    if _release(info.version) != _release(__version__):
        eyetek.status = WARN
        eyetek.detail += (
            f" (Eyetek Mouse is {__version__}; use the same version)"
        )
    checks = [eyetek]
    try:
        settings = client.settings().model_dump(mode="json")
        checks += _check_setup(client, settings)
    except ValidationError:
        # Its answers don't fit this client's models: another version
        eyetek.status = FAIL
        eyetek.detail = (
            f"{info.version} at {client.url} doesn't work with Eyetek Mouse "
            f"{__version__}: use the same version of both"
        )
        return checks, None
    except EyetekError as e:
        checks.append(Check("Setup", FAIL, f"can't read it: {e}"))
        return checks, None
    return checks, settings


def _check_setup(client, settings):
    config = MouseConfig.from_settings(settings)
    meta = client.meta()
    status = client.status()
    pipeline = status.pipeline
    checks = []
    checks.append(
        Check(
            "Profile",
            OK,
            f"{status.profile.name} (its settings are the mouse's)",
        )
    )

    # Tracking and its calibrations
    if pipeline.state == "running":
        models = pipeline.models or {}
        base = [uid for uid, model in models.items() if model == "base"]
        if base:
            checks.append(
                Check(
                    "Calibration",
                    WARN,
                    f"camera {', '.join(base)} runs uncalibrated: calibrate "
                    "on the Tracking page for accuracy",
                )
            )
        else:
            checks.append(Check("Calibration", OK, ", ".join(models.values())))
    elif pipeline.state == "stopped":
        checks.append(Check("Tracking", OK, "stopped; Eyetek Mouse starts it"))
    elif pipeline.state == "error":
        checks.append(
            Check(
                "Tracking",
                FAIL,
                f"stopped by an error: {pipeline.error or 'unknown'}. "
                "Start it again from the web app",
            )
        )
    else:
        checks.append(Check("Tracking", OK, pipeline.state))
    mode = settings["tracking"]["mode"]
    if mode == "body":
        checks.append(
            Check("Mode", OK, "Body: leaning moves the circle like a joystick")
        )

    if settings["screen"]["size_mm"] is None:
        checks.append(
            Check(
                "Screen size",
                WARN,
                "not set: the circle's size is a guess (96 pixels per inch). "
                "Set it on the Tracking page",
            )
        )
    else:
        w, h = settings["screen"]["size_mm"]
        checks.append(
            Check("Screen size", OK, f"{w / 10:.1f} × {h / 10:.1f} cm")
        )

    checks.extend(_check_gestures(client, meta, settings, config, pipeline))
    return checks


def _matching(specs, cameras):
    """The UIDs of the cameras that specs (UIDs, names, paths...) name."""
    return [
        c.camera_uid
        for c in cameras
        if {c.camera_uid, c.name, c.path, str(c.index)} & set(specs)
    ]


def _gesture_cameras(client, settings, pipeline):
    """
    The UIDs of the cameras gestures are detected on, as the server picks
    them: the gesture cameras, else the tracking cameras, else the first.
    A running pipeline says which, unless it detects none (no gesture
    model yet): then they're the ones it would use.
    """
    if pipeline.state == "running" and pipeline.gesture_cameras:
        return list(pipeline.gesture_cameras)
    cameras = client.cameras()
    if not cameras:
        return []
    for specs in (
        settings["gestures"]["cameras"],
        settings["tracking"]["cameras"],
    ):
        if specs:
            return _matching(specs, cameras)
    return [cameras[0].camera_uid]


def _check_gestures(client, meta, settings, config, pipeline):
    bound = {a: g for a, g in config.bindings.items() if g}
    checks = []
    if not bound.get("pause"):
        checks.append(
            Check(
                "Pause",
                WARN,
                "no gesture pauses the mouse: only the tray icon does",
            )
        )
    if not bound:
        return checks + [
            Check("Gestures", WARN, "none bound: the mouse can't click")
        ]
    if not settings["gestures"]["enabled"]:
        return checks + [
            Check(
                "Gestures",
                FAIL,
                "off for this profile: turn them on (Gestures page)",
            )
        ]
    uids = _gesture_cameras(client, settings, pipeline)
    if not uids:
        return checks + [Check("Gestures", FAIL, "no camera connected")]
    # Each camera has its own model: a gesture works if any has it
    available, reported = set(), set()
    for uid in uids:
        a, r = _trained_and_reported(client, meta, settings, uid)
        available.update(a)
        reported.update(r)
    for action, gesture in bound.items():
        label = f"{gesture_label(action)}: {gesture_label(gesture)}"
        if gesture not in available:
            checks.append(
                Check(
                    label, FAIL, "not trained: record it on the Gestures page"
                )
            )
        elif gesture not in reported:
            checks.append(
                Check(
                    label, FAIL, "not reported: switch it on (Gestures page)"
                )
            )
        else:
            checks.append(Check(label, OK, "trained and reported"))
    return checks


def _encodable(text, encoding):
    try:
        text.encode(encoding)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def report(checks, out=None):
    out = sys.stdout if out is None else out
    encoding = getattr(out, "encoding", None) or "utf-8"
    marks = MARKS
    if not _encodable("".join(MARKS.values()), encoding):
        marks = {k: v.ljust(2) for k, v in ASCII_MARKS.items()}
    width = max(len(c.name) for c in checks)
    for c in checks:
        line = f" {marks[c.status]} {c.name.ljust(width)}  {c.detail}"
        if not _encodable(line, encoding):  # e.g. "→" in cp1252
            line = line.encode(encoding, "replace").decode(encoding)
        print(line, file=out)
    failed = sum(c.status == FAIL for c in checks)
    warned = sum(c.status == WARN for c in checks)
    print(file=out)
    if failed:
        print(f"{failed} problem(s) to fix, {warned} warning(s).", file=out)
    elif warned:
        print(f"Ready, with {warned} warning(s).", file=out)
    else:
        print("Ready.", file=out)
    return 1 if failed else 0


def run(url=None, token=None, backend="auto"):
    from eyetek_client import Eyetek

    checks = check_system() + check_backend(backend)
    with Eyetek(url, token, timeout=10) as client:
        server_checks, settings = check_server(client)
    qt_failed = None if _qt_running() else check_qt()
    if qt_failed:
        checks.append(qt_failed)  # and Qt isn't touched here
    else:
        from PySide6.QtWidgets import QApplication

        from .app import qt_monitors
        from .ui.overlay import overlay_supported

        QApplication.instance() or QApplication([])
        monitor = (
            MouseConfig.from_settings(settings).monitor if settings else None
        )
        checks += check_display(qt_monitors(), monitor, overlay_supported())
        config = MouseConfig.from_settings(settings or {})
        checks += check_targeting(config, QApplication.platformName())
    checks += server_checks
    return report(checks)


def _qt_running():
    """Whether this process has a Qt app already (then Qt works here)."""
    module = sys.modules.get("PySide6.QtWidgets")
    return bool(module and module.QApplication.instance())
