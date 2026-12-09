"""
Runs a command's main() as a child of the app, stopped by closing its
stdin: `python -m eyetek_app.child MODULE:FUNCTION [ARGS...]`.

When stdin ends, the child gets a Ctrl+C of its own (interrupt_main), and
quits the way it does in a terminal: the server stops its workers and
frees its ports. That works on Windows too, where there's no signal to
send a process without a console. And if the app dies, its end of the pipe
closes all the same, so no server is left running without it. SIGTERM and
SIGHUP count as Ctrl+C too: at logout, the session stops every process of
the app at once.

Only the first of these interrupts: at logout the signal comes, then the
app closes the pipe, and a second KeyboardInterrupt in the middle of the
server's cleanup would cut it short.
"""

import _thread
import faulthandler
import importlib
import os
import signal
import sys
import threading


def interrupt_at_eof(fd):
    """
    Wait for the end of the file, then interrupt the main thread. Read
    from the descriptor, not sys.stdin: a thread still waiting in
    sys.stdin.read() when the child quits by itself (a SIGTERM) holds its
    lock, and Python aborts at exit.
    """
    try:
        while os.read(fd, 4096):
            pass
    except OSError:
        pass
    _thread.interrupt_main(signal.SIGINT)


def take_stdin():
    """
    Stdin's pipe, for a thread to read, with stdin itself on the null
    device. On Windows, while a thread waits reading a pipe, any other use
    of its handle waits too: C runtimes look at the standard handles as
    their libraries load, and an import (numpy's) hangs.
    """
    fd = os.dup(sys.stdin.fileno())
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, sys.stdin.fileno())  # SetStdHandle too, on Windows
    os.close(null)
    return fd


class InterruptOnce:
    """A signal handler: KeyboardInterrupt the first time, then nothing."""

    def __init__(self):
        self.interrupted = False

    def __call__(self, signum, frame):
        if not self.interrupted:
            self.interrupted = True
            raise KeyboardInterrupt


# Every this many seconds, the stacks of all threads to stderr (the log):
# where a child that says nothing hangs (e.g. in CI, see installers/smoke.py).
# Not a PYTHON* variable, which the children's -I ignores.
STACKS_ENV = "EYETEK_STACKS_EVERY_S"


def run(spec, args):
    module, _, name = spec.partition(":")
    main = getattr(importlib.import_module(module), name)
    sys.argv = [module, *args]
    return main()


def main():
    if len(sys.argv) < 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    # SIGINT always, as interrupt_main does nothing to an ignored one; the
    # others unless ignored (nohup's SIGHUP)
    handler = InterruptOnce()
    signal.signal(signal.SIGINT, handler)
    for name in ("SIGTERM", "SIGHUP"):
        signum = getattr(signal, name, None)  # no SIGHUP on Windows
        if signum is not None and signal.getsignal(signum) != signal.SIG_IGN:
            signal.signal(signum, handler)
    every = os.environ.get(STACKS_ENV)
    if every:
        faulthandler.dump_traceback_later(float(every), repeat=True)
    if sys.stdin is not None:
        threading.Thread(
            target=interrupt_at_eof,
            args=(take_stdin(),),
            name="eyetek-parent",
            daemon=True,
        ).start()
    try:
        return run(sys.argv[1], sys.argv[2:])
    except KeyboardInterrupt:  # before the command could catch it
        return 130


# The server's workers are spawned: they import this module again, as
# __mp_main__, and mustn't run it
if __name__ == "__main__":
    sys.exit(main())
