"""
The `eyetek` command:

    eyetek serve        run the server (engine, HTTP API, web UI)
    eyetek status       show a running server's status
    eyetek cameras      list the cameras Eyetek can use
    eyetek models       list tracking calibrations and gesture models
    eyetek doctor       check that this machine can run Eyetek
    eyetek openapi      print the HTTP API's OpenAPI schema
    eyetek mouse        move the pointer and click (needs eyetek-mouse)
    eyetek demo         run the Qt demo app (needs eyetek-demo)
    eyetek train-gestures, eyetek evaluate-gestures
                        gesture model tools
    eyetek train-tracking, eyetek evaluate-tracking
                        gaze (tracking) model tools
"""

import argparse
import json
import os
import secrets
import socket
import sys
import time

from . import __version__
from .addresses import WEB_API_PORT


TOKEN_ENV_VAR = "EYETEK_TOKEN"


def _lan_address():
    """This machine's address on the local network (best effort)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packets are sent
            return s.getsockname()[0]
    except OSError:
        return socket.gethostname()


# --- serve -----------------------------------------------------------------


def serve(args):
    from .common import MainProgram

    class ServeProgram(MainProgram):
        def parse_args(self):
            return args

        def run(self, zmq_mgr, args=None):
            return run_server(self, args)

    return ServeProgram()()


def run_server(program, args):
    import logging
    import webbrowser

    from .addresses import get_port, get_web_api_addr
    from .api.app import create_app
    from .api.security import SecurityConfig
    from .api.uvicorn import threaded_web_server
    from .common import BadInput
    from .engine import Engine
    from .settings import ProfileNotFound, SettingsTooNew

    logger = logging.getLogger("eyetek.serve")

    # Only one Eyetek server at a time (the bus ports are fixed)
    program.single_instance(get_port("singleton"))

    public = args.public
    token = args.token or os.environ.get(TOKEN_ENV_VAR)
    if public and not token:
        token = secrets.token_urlsafe(24)
    security = SecurityConfig(token=token, check_host=not public)

    try:
        engine = program.enter_context(
            Engine(public=public, log_queue=program.log_queue)
        )
    except SettingsTooNew as e:
        raise BadInput(str(e)) from None
    if args.profile:
        try:
            engine.activate_profile(args.profile)
        except ProfileNotFound as e:
            ids = ", ".join(p.id for p in engine.settings.profiles())
            raise BadInput(f"{e}; the profiles are: {ids}")
    app = create_app(engine, security=security, dev=args.dev)
    addr = get_web_api_addr(port=args.port, public=public)
    program.enter_context(threaded_web_server(addr, app=app))

    host = _lan_address() if public else "127.0.0.1"
    url = f"http://{host}:{args.port}/"
    if token:
        url += f"?token={token}"
    if public:
        logger.warning(
            "Listening on all network interfaces; requests need the token"
        )
    print(f"Eyetek {__version__} is running: {url}", flush=True)

    if args.start or engine.settings.get().autostart:
        try:
            engine.start_pipeline()
        except Exception as e:
            logger.error("Could not start the pipeline: %s", e)
    if args.open:
        webbrowser.open(url)

    # Run until interrupted (Ctrl-C) or stopped
    while not program.stop_event.is_set():
        time.sleep(0.5)


# --- status ----------------------------------------------------------------


def status(args):
    from eyetek_client import Eyetek, EyetekError

    try:
        with Eyetek(args.url, token=args.token) as client:
            data = client.status()
    except EyetekError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(data.model_dump_json(indent=2))
        return 0
    pipeline = data.pipeline
    print(f"Eyetek {data.version} at {client.url}")
    print(f"Pipeline: {pipeline.state}")
    if pipeline.error:
        print(f"  Error: {pipeline.error}")
    for camera in pipeline.cameras:
        line = f"  Camera: {camera.name} ({camera.camera_uid})"
        roles = []
        if camera.camera_uid in pipeline.tracking_cameras:
            model = pipeline.models.get(camera.camera_uid)
            roles.append(f"tracking, model {model}")
        if camera.camera_uid in pipeline.gesture_cameras:
            roles.append("gestures")
        if roles:
            line += ": " + "; ".join(roles)
        print(line)
    if data.recording:
        print(f"Recording: {data.recording.path}")
    if data.session:
        print(f"Busy with {data.session.owner}")
    for job in data.jobs:
        progress = f" {job.step}/{job.total}" if job.step else ""
        print(f"Job: {job.kind} {job.state}{progress}")
    return 0


# --- cameras, models -------------------------------------------------------


def cameras(args):
    from .camera import list_opencv_cameras

    found = list_opencv_cameras()
    if args.json:
        print(json.dumps([c._asdict() for c in found], indent=2))
        return 0
    if not found:
        print("No cameras found")
        return 1
    for c in found:
        print(f"{c.index}: {c.name} [{c.backend_name}] {c.camera_uid}")
    return 0


def models(args):
    from .registry import ModelRegistry
    from .settings import SettingsStore, SettingsTooNew

    registry = ModelRegistry()
    try:
        store = SettingsStore()
    except SettingsTooNew as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    kinds = [args.kind] if args.kind else ["tracking", "gesture"]
    infos = [i for kind in kinds for i in registry.list(kind)]
    if args.json:
        print(json.dumps([i.model_dump() for i in infos], indent=2))
        return 0
    # In use: chosen by any profile
    active = set()
    for profile in store.profiles():
        settings = store.settings_of(profile.id)
        active |= set(settings.tracking.calibrations.values())
        active |= set(settings.gestures.models.values())
    for info in infos:
        created = time.strftime(
            "%Y-%m-%d %H:%M", time.localtime((info.created_ms or 0) / 1000)
        )
        marks = "*" if info.id in active else " "
        details = info.label or ""
        if info.loss is not None:
            details += f" loss={info.loss:.2f}"
        if info.gestures:
            details += f" {len(info.gestures)} gestures"
        if not info.usable:
            details += f" UNUSABLE: {info.problem}"
        camera = info.camera_uid or "?"
        print(
            f"{marks} {info.kind:8} {info.id}  {created}  {camera} {details}"
        )
    return 0


# --- openapi ---------------------------------------------------------------


def openapi(args):
    from .api.app import create_app

    schema = create_app(None, webui_dir="").openapi()
    text = json.dumps(schema, indent=2) + "\n"
    if args.output:
        with open(args.output, "w") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


# --- doctor ----------------------------------------------------------------


def doctor(args):
    from .doctor import run_checks

    return run_checks(camera_test=not args.no_camera_test)


# --- delegated tools -------------------------------------------------------


def _delegate(prog, module, argv):
    """Run another tool's main(), which parses sys.argv itself."""
    import importlib

    try:
        main = importlib.import_module(module).main
    except ModuleNotFoundError as e:
        root = (e.name or "").split(".")[0]
        if prog == "mouse" and root in ("eyetek_mouse", "PySide6"):
            print("This needs Eyetek Mouse: pip install eyetek-mouse")
            return 1
        if root in ("eyetek_demo", "PySide6"):
            print("This needs the demo app: pip install eyetek-demo")
            return 1
        raise
    sys.argv = [f"eyetek {prog}", *argv]
    return main()


DELEGATED = {
    "mouse": (
        "eyetek_mouse.cli",
        "move the pointer and click with gestures (needs eyetek-mouse)",
    ),
    "demo": ("eyetek_demo.gui", "run the Qt demo app (needs eyetek-demo)"),
    "train-gestures": (
        "eyetek.gestures.train",
        "retrain a camera's gesture model from its recordings",
    ),
    "evaluate-gestures": (
        "eyetek.gestures.evaluate",
        "cross-validate a camera's gesture model",
    ),
    "train-tracking": (
        "eyetek.model.train",
        "train the base gaze model from recordings",
    ),
    "evaluate-tracking": (
        "eyetek.model.evaluate",
        "measure a gaze model's accuracy on recordings",
    ),
}


# --- main ------------------------------------------------------------------


def add_serve_arguments(parser):
    parser.add_argument(
        "--port", type=int, default=WEB_API_PORT, help="HTTP port"
    )
    parser.add_argument(
        "--public",
        action="store_true",
        help="listen on all network interfaces (requires a token, generated "
        "unless given)",
    )
    parser.add_argument(
        "--token",
        help=f"access token required by the API (or ${TOKEN_ENV_VAR})",
    )
    parser.add_argument(
        "--profile",
        metavar="ID",
        help="use this profile's settings (default: the Default profile)",
    )
    parser.add_argument(
        "--start",
        action="store_true",
        help="start the pipeline from the settings right away",
    )
    parser.add_argument(
        "--open", action="store_true", help="open the web UI in a browser"
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help="allow the web UI's dev server (localhost:5173)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="verbose logging"
    )


def get_parser():
    parser = argparse.ArgumentParser(
        "eyetek", description="Webcam eye, head, and gesture tracking."
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("serve", help="run the server")
    add_serve_arguments(p)
    p.set_defaults(func=serve)

    p = sub.add_parser("status", help="show a running server's status")
    p.add_argument(
        "--url",
        help=f"server URL (default: $EYETEK_URL, else "
        f"http://127.0.0.1:{WEB_API_PORT})",
    )
    p.add_argument("--token", help=f"access token (or ${TOKEN_ENV_VAR})")
    p.add_argument("--json", action="store_true", help="print raw JSON")
    p.set_defaults(func=status)

    p = sub.add_parser("cameras", help="list available cameras")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.set_defaults(func=cameras)

    p = sub.add_parser("models", help="list trained models (* = active)")
    p.add_argument("kind", nargs="?", choices=["tracking", "gesture"])
    p.add_argument("--json", action="store_true", help="print JSON")
    p.set_defaults(func=models)

    p = sub.add_parser("doctor", help="check this machine's setup")
    p.add_argument(
        "--no-camera-test",
        action="store_true",
        help="don't try to open the first camera",
    )
    p.set_defaults(func=doctor)

    p = sub.add_parser("openapi", help="print the API's OpenAPI schema")
    p.add_argument("-o", "--output", help="write to a file")
    p.set_defaults(func=openapi)

    for name, (module, help) in DELEGATED.items():
        p = sub.add_parser(name, help=help, add_help=False)
        p.add_argument("args", nargs=argparse.REMAINDER)
        # Listed for --help only; main() routes these before parsing
    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)

    # Delegated tools parse their own arguments. They're routed here because
    # argparse's REMAINDER won't take leading options (e.g. `demo -h`).
    if argv and argv[0] in DELEGATED:
        module = DELEGATED[argv[0]][0]
        return _delegate(argv[0], module, argv[1:]) or 0

    parser = get_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    return args.func(args) or 0


def serve_main():
    """`eyetek-server`: shortcut for `eyetek serve`."""
    parser = argparse.ArgumentParser("eyetek-server")
    parser.add_argument("--version", action="version", version=__version__)
    add_serve_arguments(parser)
    return serve(parser.parse_args()) or 0
