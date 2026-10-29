"""`eyetek doctor`: check that this machine can run Eyetek."""

import contextlib
import glob
import os
import platform
import socket
import sys
import threading

import rich


OK, WARN, FAIL = "ok", "warn", "fail"
_MARKS = {
    OK: "[green]✓[/green]",
    WARN: "[yellow]![/yellow]",
    FAIL: "[red]✗[/red]",
}


class Report:
    def __init__(self):
        self.failures = 0

    def add(self, level, what, detail=""):
        if level == FAIL:
            self.failures += 1
        line = f"{_MARKS[level]} {what}"
        if detail:
            line += f" [dim]{detail}[/dim]"
        rich.print(line)


def _check_python(report):
    version = platform.python_version()
    level = OK if sys.version_info >= (3, 12) else FAIL
    report.add(level, f"Python {version}", sys.executable)


def _check_torch(report):
    try:
        import torch

        from .device import get_device
    except Exception as e:
        report.add(FAIL, "PyTorch", str(e))
        return
    if torch.cuda.is_available():
        gpu = torch.cuda.get_device_name(0)
        report.add(OK, f"PyTorch {torch.__version__}", f"CUDA: {gpu}")
    else:
        report.add(OK, f"PyTorch {torch.__version__}", "CPU only")
    try:
        report.add(OK, f"Model device: {get_device()}")
    except Exception as e:
        report.add(FAIL, "Model device", str(e))


@contextlib.contextmanager
def _quiet_stderr():
    """
    Silence stderr at the file-descriptor level: MediaPipe's native code
    logs there directly (e.g. "absl::InitializeLog"), past Python logging.
    """
    sys.stderr.flush()
    saved = os.dup(2)
    try:
        with open(os.devnull, "w") as devnull:
            os.dup2(devnull.fileno(), 2)
        yield
    finally:
        sys.stderr.flush()
        os.dup2(saved, 2)
        os.close(saved)


def _check_mediapipe(report):
    try:
        import mediapipe

        from .assets import get_mediapipe_model_path
        from .mediapipe import BaseOptions, FaceLandmarker
        from .mediapipe import FaceLandmarkerOptions
    except Exception as e:
        report.add(FAIL, "MediaPipe", str(e))
        return
    missing = [
        name
        for name in ("face_landmarker.task", "pose_landmarker_lite.task")
        if not os.path.isfile(get_mediapipe_model_path(name))
    ]
    if missing:
        report.add(FAIL, "MediaPipe models", "missing: " + ", ".join(missing))
        return
    try:
        options = FaceLandmarkerOptions(
            base_options=BaseOptions(
                model_asset_path=get_mediapipe_model_path(
                    "face_landmarker.task"
                )
            )
        )
        with _quiet_stderr():
            FaceLandmarker.create_from_options(options).close()
    except Exception as e:
        report.add(FAIL, f"MediaPipe {mediapipe.__version__}", str(e))
        return
    report.add(OK, f"MediaPipe {mediapipe.__version__}", "face model loads")


def _open_camera(camera, result):
    try:
        import cv2 as cv

        cap = cv.VideoCapture(camera.index, camera.backend_code)
        try:
            ok, frame = cap.read() if cap.isOpened() else (False, None)
        finally:
            cap.release()
        result.append(frame.shape if ok else None)
    except Exception as e:
        result.append(e)


def _check_cameras(report, camera_test):
    try:
        import cv2 as cv

        from .camera import list_opencv_cameras

        cameras = list_opencv_cameras()
    except Exception as e:
        report.add(FAIL, "Cameras", str(e))
        return
    report.add(OK, f"OpenCV {cv.__version__}")

    if sys.platform.startswith("linux"):
        unreadable = [
            p for p in glob.glob("/dev/video*") if not os.access(p, os.R_OK)
        ]
        if unreadable:
            report.add(
                FAIL,
                "Camera permissions",
                f"can't read {', '.join(unreadable)}; add yourself to the "
                "'video' group (sudo usermod -aG video $USER) and log in "
                "again",
            )

    if not cameras:
        report.add(FAIL, "Cameras", "none found")
        return
    for c in cameras:
        report.add(OK, f"Camera {c.index}: {c.name}", c.camera_uid)

    if camera_test:
        result = []
        thread = threading.Thread(
            target=_open_camera, args=(cameras[0], result), daemon=True
        )
        thread.start()
        thread.join(15)
        outcome = result[0] if result else "timed out"
        if isinstance(outcome, tuple):
            h, w = outcome[:2]
            report.add(OK, f"Read a frame from {cameras[0].name}", f"{w}x{h}")
        else:
            hint = ""
            if sys.platform == "darwin":
                hint = "; allow camera access for this terminal app"
            report.add(
                FAIL,
                f"Couldn't read from {cameras[0].name}",
                f"{outcome or 'no frame'} (in use by another app?{hint})",
            )


def _check_video(report):
    try:
        import av

        av.codec.Codec("mpeg4", "w")
    except Exception as e:
        report.add(FAIL, "Video encoding (PyAV)", str(e))
        return
    report.add(OK, f"PyAV {av.__version__}", "mpeg4 encoder available")


def _check_data(report):
    from .common import get_app_dir
    from .registry import ModelRegistry
    from .settings import SettingsStore

    try:
        app_dir = get_app_dir()
        probe = os.path.join(app_dir, ".doctor")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
    except OSError as e:
        report.add(FAIL, "Data directory", str(e))
        return
    report.add(OK, "Data directory", app_dir)
    try:
        registry = ModelRegistry()
        n_tracking = len(registry.list("tracking"))
        n_gesture = len(registry.list("gesture"))
        SettingsStore().get()
    except Exception as e:
        report.add(FAIL, "Models and settings", str(e))
        return
    level = OK if n_tracking else WARN
    detail = "" if n_tracking else "calibrate before tracking"
    report.add(level, f"{n_tracking} tracking calibrations", detail)
    report.add(OK, f"{n_gesture} gesture models")


def _check_ports(report):
    from .addresses import WEB_API_PORT, get_port

    busy = []
    for name in ("singleton", "event_sink", "event_pub", "public_events"):
        port = get_port(name)
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                busy.append(port)
    if busy:
        report.add(
            WARN,
            "Ports in use: " + ", ".join(map(str, busy)),
            "is Eyetek already running? (eyetek status)",
        )
    else:
        report.add(
            OK,
            "Ports free",
            f"HTTP {WEB_API_PORT}, ZMQ {get_port('singleton')}+",
        )


def _check_optional(report):
    try:
        import importlib.util

        if importlib.util.find_spec("eyetek_demo") is None:
            raise ImportError
        report.add(OK, "Demo app", "installed: eyetek demo")
    except ImportError:
        report.add(
            WARN,
            "Demo app not installed",
            "optional: pip install eyetek-demo",
        )


def run_checks(camera_test=True):
    from . import __version__

    rich.print(f"[bold]Eyetek {__version__}[/bold] on {platform.platform()}")
    report = Report()
    for check in (
        _check_python,
        _check_torch,
        _check_mediapipe,
        lambda r: _check_cameras(r, camera_test),
        _check_video,
        _check_data,
        _check_ports,
        _check_optional,
    ):
        try:
            check(report)
        except Exception as e:
            report.add(FAIL, "Check failed", repr(e))
    if report.failures:
        rich.print(f"[red]{report.failures} problem(s) found[/red]")
        return 1
    rich.print("[green]All good[/green]")
    return 0
