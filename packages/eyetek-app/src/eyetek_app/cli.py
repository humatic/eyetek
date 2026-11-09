"""
The `eyetek-app` command: Eyetek as a desktop app, a tray icon over
Eyetek's server and Eyetek Mouse. What installers start.
"""

import argparse
import logging
import sys

from eyetek.addresses import WEB_API_PORT

from . import __version__


logger = logging.getLogger(__name__)


def get_parser():
    parser = argparse.ArgumentParser(
        "eyetek-app",
        description="Run Eyetek as a desktop app: a tray icon that runs "
        "Eyetek's server and Eyetek Mouse, and opens Eyetek's web app.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--port",
        type=int,
        default=WEB_API_PORT,
        help=f"the server's HTTP port (default: {WEB_API_PORT})",
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="started at login: don't open the web app, and give the "
        "desktop's tray a moment to come up",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="log more detail"
    )
    return parser


def configure_logging(verbose, path):
    handlers = [logging.FileHandler(path, encoding="utf-8")]
    if sys.stderr is not None:  # none under pythonw.exe
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s: %(message)s",
        handlers=handlers,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if verbose:
        logging.getLogger("eyetek_app").setLevel(logging.DEBUG)


def qt_fails():
    """
    Why Qt can't start here, if it can't (Linux: no display, a missing
    library such as libxcb-cursor0). Qt aborts the process it fails in,
    before a window could say why, so it's tried in another first, and
    said in a desktop notification.
    """
    if not sys.platform.startswith("linux"):
        return None
    from eyetek_mouse.doctor import check_qt
    from eyetek_mouse.ui.notify import Notifier

    check = check_qt()
    if check is None:
        return None
    notifier = Notifier()
    notifier.notify("Eyetek can't start", check.detail)
    notifier.close()
    return check.detail


def main(argv=None):
    args = get_parser().parse_args(sys.argv[1:] if argv is None else argv)

    from .app import logs_path

    configure_logging(args.verbose, logs_path())
    why = qt_fails()
    if why:
        logger.error("%s", why)
        return 1

    from PySide6.QtWidgets import QApplication

    from .app import EyetekApp
    from .instance import ask_running, claim, server_name

    # Before asking another launch: Qt's sockets want an application
    _qt = QApplication.instance() or QApplication(sys.argv[:1])
    name = server_name()
    lock = claim()
    if lock is None:
        if ask_running(name):
            logger.info("Eyetek is running: opening it")
        else:
            logger.warning("Eyetek is running, but doesn't answer")
        return 0
    app = EyetekApp(args.port, login=args.login, instance_name=name, lock=lock)
    return app.run() or 0
