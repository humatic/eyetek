"""
The app's child processes, Eyetek's server and Eyetek Mouse: how each is
started, stopped (by closing its stdin: see child.py) and logged, and a
Keeper that starts one again after a crash, waiting longer each time,
until it fails too often to be worth it.

Each child leads a process group of its own (on Linux and macOS), with the
server's workers in it: killing the group when the server won't quit, or
after it crashed, ends them too. They'd otherwise go on, holding the
camera. (Windows has no groups to kill: see docs/development.md.)
"""

import logging
import os
import signal
import subprocess
import sys
import time


logger = logging.getLogger(__name__)

BACKOFF_S = (1, 5)  # the waits before the restarts
FAILURES = len(BACKOFF_S) + 1  # crashes within WINDOW_S: it stays stopped
WINDOW_S = 60.0
LOG_MAX_BYTES = 5_000_000  # a bigger log is moved to .1 at the start
STOP_S = 15.0  # how long a child has to quit before it's killed
# What an AppImage's runtime tells the app about itself, not for children
APPIMAGE_ENV = ("APPIMAGE", "APPDIR", "ARGV0", "OWD")


def python():
    """
    The Python for the children. On Windows, the app may run as
    pythonw.exe (no console); the children run as python.exe, with their
    output in their logs and no console window (CREATE_NO_WINDOW).
    """
    exe = sys.executable
    head, tail = os.path.split(exe)
    if tail.lower() == "pythonw.exe":
        console = os.path.join(head, "python.exe")
        if os.path.exists(console):
            return console
    return exe


# Isolated as PyApp runs the app: no PYTHONPATH or PYTHONHOME set by other
# software, no module shadowed by a file in the working folder. Unbuffered,
# so the logs are up to date, and in UTF-8 whatever the system's locale.
PYTHON_FLAGS = ["-I", "-u", "-X", "utf8"]


def server_command(port):
    return [
        python(),
        *PYTHON_FLAGS,
        "-m",
        "eyetek_app.child",
        "eyetek.cli:serve_main",
        "--port",
        str(port),
    ]


def mouse_command(url):
    # The mouse reads its stdin itself (see eyetek_mouse.app.read_commands)
    return [
        python(),
        *PYTHON_FLAGS,
        "-m",
        "eyetek_mouse",
        "--controlled",
        "--url",
        url,
    ]


def rotate(path, max_bytes=LOG_MAX_BYTES):
    try:
        if os.path.getsize(path) > max_bytes:
            os.replace(path, path + ".1")
    except OSError:  # e.g. on Windows, while an old child still has it open
        pass


def kill_group(process):
    """Kill a child and its process group (just the child, on Windows)."""
    if sys.platform == "win32":
        process.kill()
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:  # gone already
        pass


class Child:
    """One child process, its output appended to its log."""

    def __init__(self, name, command, log_path, stop_s=STOP_S, cwd=None):
        self.name = name
        self.command = command
        self.log_path = log_path
        self.cwd = cwd
        self.stop_s = stop_s
        self.process = None
        rotate(log_path)

    @property
    def started(self):
        return self.process is not None

    def poll(self):
        """Its exit code, or None while it runs (or never started)."""
        return None if self.process is None else self.process.poll()

    def start(self):
        env = {k: v for k, v in os.environ.items() if k not in APPIMAGE_ENV}
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW
        with open(self.log_path, "ab") as log:
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            log.write(f"\n--- {self.name} started {stamp} ---\n".encode())
            log.flush()
            self.process = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                cwd=self.cwd,
                creationflags=flags,
                # Ctrl+C in a terminal reaches the app only: it stops them
                start_new_session=sys.platform != "win32",
            )
        logger.info("Started %s (pid %d)", self.name, self.process.pid)

    def send(self, line):
        """A line to its stdin (the mouse's commands)."""
        if self.process is None or self.process.poll() is not None:
            return
        try:
            self.process.stdin.write(line.encode() + b"\n")
            self.process.stdin.flush()
        except OSError:  # it's quitting
            pass

    def stop(self):
        """Close its stdin, and kill it if it hasn't quit meanwhile."""
        process, self.process = self.process, None
        if process is None:
            return None
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            code = process.wait(self.stop_s)
        except subprocess.TimeoutExpired:
            logger.warning("%s didn't quit: killing it", self.name)
            kill_group(process)
            code = process.wait()
        logger.info("Stopped %s (%s)", self.name, code)
        return code

    def forget(self):
        """After it exited by itself: ready to start again."""
        process, self.process = self.process, None
        if process is None:
            return
        if process.returncode is not None and process.returncode < 0:
            kill_group(process)  # it crashed: what it left goes too
        try:
            process.stdin.close()
        except OSError:
            pass


class Keeper:
    """
    Keeps a child running while it's wanted. tick() says what happened:
    "started", "exited" (it crashed, and starts again soon), "failed" (it
    crashed too often, or exited with one of the `final` codes, which
    starting again won't help: `failed` says how), or "off": it quit by
    itself with code 0, which for the mouse means someone chose Quit in its
    menu.
    """

    def __init__(self, child, exit_0_is_off=False, final=None):
        self.child = child
        self.exit_0_is_off = exit_0_is_off
        self.final = final or {}  # exit code -> why it failed
        self.wanted = False
        self.failed = None
        self._crashes = []  # when
        self._start_at = 0.0

    @property
    def running(self):
        return self.child.started and self.child.poll() is None

    def want(self, on):
        if on and not self.wanted:
            self.wanted, self.failed = True, None
            self._crashes.clear()
            self._start_at = 0.0
        elif not on:
            self.wanted = False
            self.child.stop()

    def tick(self, now):
        if not self.wanted:
            return None
        if self.child.started:
            code = self.child.poll()
            if code is None:
                return None
            self.child.forget()
            if code == 0 and self.exit_0_is_off:
                logger.info("%s quit", self.child.name)
                self.wanted = False
                return "off"
            if code in self.final:
                logger.error("%s stopped (code %s)", self.child.name, code)
                self.wanted, self.failed = False, self.final[code]
                return "failed"
            return self._crashed(code, now)
        if now < self._start_at:
            return None
        try:
            self.child.start()
        except OSError as e:
            logger.error("Can't start %s: %s", self.child.name, e)
            self.wanted, self.failed = False, f"can't start: {e}"
            return "failed"
        return "started"

    def _crashed(self, code, now):
        self._crashes = [t for t in self._crashes if now - t < WINDOW_S]
        self._crashes.append(now)
        if len(self._crashes) >= FAILURES:
            logger.error(
                "%s stopped %d times in a row (last code %s): giving up",
                self.child.name,
                len(self._crashes),
                code,
            )
            self.wanted = False
            self.failed = f"stopped with code {code}"
            return "failed"
        wait = BACKOFF_S[min(len(self._crashes), len(BACKOFF_S)) - 1]
        logger.warning(
            "%s stopped (code %s): starting it again in %ds",
            self.child.name,
            code,
            wait,
        )
        self._start_at = now + wait
        return "exited"
