"""
The `eyetek-mouse` command (also `eyetek mouse`):

    eyetek-mouse            move the pointer and click, until stopped
    eyetek-mouse doctor     check this computer and Eyetek's setup
"""

import argparse
import logging
import sys

from . import __version__


BACKENDS = ("auto", "xtest", "uinput", "win32", "macos")


def get_parser():
    parser = argparse.ArgumentParser(
        "eyetek-mouse",
        description="Move the mouse pointer where you point, and click with "
        "gestures, using a running Eyetek (eyetek serve). Its settings are "
        "on the Mouse page of Eyetek's web app.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "command",
        nargs="?",
        choices=("run", "doctor"),
        default="run",
        help="run (default), or check the setup",
    )
    parser.add_argument(
        "--url", help="Eyetek's address (default: $EYETEK_URL, else localhost)"
    )
    parser.add_argument(
        "--token", help="access token, for an Eyetek started with --public"
    )
    parser.add_argument(
        "--backend",
        choices=BACKENDS,
        default="auto",
        help="how to move the pointer (default: the first that works here)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="draw the circle, but only log the clicks; the pointer stays",
    )
    parser.add_argument(
        "--no-start",
        action="store_true",
        help="don't start tracking if it isn't running",
    )
    parser.add_argument(
        "--no-overlay", action="store_true", help="don't draw the circle"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="log more detail"
    )
    # Run by Eyetek's app (eyetek-app), whose tray icon stands in for the
    # mouse's: commands come on stdin, and its end quits
    parser.add_argument(
        "--controlled", action="store_true", help=argparse.SUPPRESS
    )
    return parser


def main(argv=None):
    args = get_parser().parse_args(sys.argv[1:] if argv is None else argv)
    # Verbose is about the mouse: the libraries' details stay out
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.verbose:
        logging.getLogger("eyetek_mouse").setLevel(logging.DEBUG)

    if args.command == "doctor":
        from .doctor import run

        return run(args.url, args.token, args.backend)

    from .app import Options, run

    return run(
        Options(
            url=args.url,
            token=args.token,
            backend="dry-run" if args.dry_run else args.backend,
            start_tracking=not args.no_start,
            overlay=not args.no_overlay,
            controlled=args.controlled,
        )
    )
