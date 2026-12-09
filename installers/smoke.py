"""
Tries an installer the way a user would (in CI): runs it, or the app it
installed, and waits for the app's first run to install Python and the
packages, start the server, and the server to answer. With Eyetek's data
in a folder of its own, Eyetek Mouse off and no browser.

    python installers/smoke.py COMMAND... [--timeout S]

COMMAND is Setup.exe (which installs, then starts the app), the .app's
executable, or the AppImage. Then it quits the app, checks the server
went with it, and prints the logs.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request


HEALTH = "http://127.0.0.1:8080/api/v1/health"


def answers():
    try:
        with urllib.request.urlopen(HEALTH, timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def print_logs(home):
    logs = os.path.join(home, "logs")
    for name in ("app.log", "server.log", "mouse.log"):
        path = os.path.join(logs, name)
        if os.path.exists(path):
            print(f"\n===== {name}")
            with open(path, errors="replace") as f:
                print(f.read()[-20000:])


def stop(process):
    """
    Quit the app. As at logout, every process of the app gets SIGTERM (an
    AppImage's runtime doesn't pass it on); on Windows, the tree is killed.
    Then nothing may answer: the app stops its server.
    """
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/IM", "eyetek.exe"], check=False
        )
        return True
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    end = time.monotonic() + 60
    while time.monotonic() < end:
        process.poll()  # reaped: a zombie still counts in its group
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.5)
    else:
        print("The app didn't quit on SIGTERM")
        os.killpg(process.pid, signal.SIGKILL)
        return False
    process.wait()
    for _ in range(60):  # the server's own group, after its pipe closed
        if not answers():
            return True
        time.sleep(0.5)
    print("The server still answers after the app quit")
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", nargs="+")
    parser.add_argument("--timeout", type=float, default=900)
    args = parser.parse_args()

    if answers():
        sys.exit("Something already answers at " + HEALTH)
    home = tempfile.mkdtemp(prefix="eyetek-smoke-")
    with open(os.path.join(home, "app.json"), "w") as f:
        json.dump({"mouse": False}, f)
    env = dict(
        os.environ,
        EYETEK_HOME=home,
        QT_QPA_PLATFORM="offscreen",
        # A browser that does nothing (webbrowser runs $BROWSER's command)
        BROWSER=f'"{sys.executable}" -c pass %s',
        APPIMAGE_EXTRACT_AND_RUN="1",  # no FUSE needed
        # Where the server is, in its log, should it hang (eyetek_app.child)
        EYETEK_STACKS_EVERY_S="120",
    )

    start = time.monotonic()
    process = subprocess.Popen(
        args.command,
        env=env,
        start_new_session=sys.platform != "win32",  # a group to signal
    )
    ok = False
    try:
        while time.monotonic() - start < args.timeout:
            if answers():
                ok = True
                break
            # Setup.exe exits once it has started the app: that's fine
            code = process.poll()
            if code not in (None, 0):
                print(f"{args.command[0]} exited with code {code}")
                break
            time.sleep(5)
        elapsed = time.monotonic() - start
        if ok:
            print(f"Eyetek answers, {elapsed:.0f} s after the start")
        else:
            print(f"Eyetek didn't answer in {elapsed:.0f} s")
    finally:
        stopped = stop(process)
        print_logs(home)
    sys.exit(0 if ok and stopped else 1)


if __name__ == "__main__":
    main()
