"""Running an Eyetek server as a child process."""

import os
import signal
import subprocess
import sys
import time

from contextlib import contextmanager

from ._base import EyetekError
from .client import Eyetek


# Seconds the server gets to shut down cleanly before it's killed
STOP_TIMEOUT = 20


@contextmanager
def serve(*args, port=8080, token=None, python=None, env=None, timeout=60):
    """
    Start `eyetek serve` in a child process (Eyetek must be installed for
    `python`, default: this interpreter), wait until it answers, and yield a
    client for it. The server is stopped on exit. Extra `args` are passed to
    `eyetek serve` (e.g. "--start").

    The server runs in its own process, so a crash there can't take the
    calling application down with it.
    """
    cmd = [python or sys.executable, "-m", "eyetek", "serve"]
    cmd += ["--port", str(port), *args]
    if token:
        cmd += ["--token", token]
    kwargs = {}
    if sys.platform == "win32":
        # Lets the server be stopped with CTRL_BREAK_EVENT
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen(cmd, env={**os.environ, **(env or {})}, **kwargs)
    client = Eyetek(f"http://127.0.0.1:{port}", token=token)
    try:
        deadline = time.monotonic() + timeout
        while not client.is_running():
            if proc.poll() is not None:
                raise EyetekError(f"eyetek serve exited ({proc.returncode})")
            if time.monotonic() > deadline:
                raise EyetekError("Timed out waiting for eyetek serve")
            time.sleep(0.25)
        yield client
    finally:
        client.close()
        _stop(proc)


def _stop(proc):
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        proc.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        proc.send_signal(signal.SIGINT)  # graceful shutdown
    try:
        proc.wait(STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
