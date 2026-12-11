"""
Starting the app at login, the system's own way: an XDG autostart entry
(Linux), a LaunchAgent (macOS), or the Run key in the registry (Windows).
Whether it's on is what the system has, never a copy of it.

The command is how the app was started: the installed app, not the
Python inside it. That's the AppImage on Linux, else the installers'
launcher (it puts its path in $EYETEK_LAUNCHER: see installers/), the
executable inside the .app on macOS; else this Python, for a source or
pip install. An installed app can move, so the app refreshes the entry at
each start, if it's on and an installed app runs: a copy run from source
doesn't take an installed app's place.
"""

import configparser
import os
import plistlib
import subprocess
import sys


NAME = "Eyetek"
APP_ID = "com.humaticlabs.eyetek"  # the LaunchAgent's label
# Velopack's pack id on Linux (vpk --packId; installers/build.py): its
# AppImage has <id>.desktop at the top
PACK_ID = "eyetek"
LOGIN_ARGS = ["--login"]
LAUNCHER_ENV = "EYETEK_LAUNCHER"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Where Task Manager's Startup apps turn a Run entry off, leaving it be: a
# binary value of the same name, whose first byte is odd when it's off
APPROVED_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
)
RUN_MAX = 260  # characters Windows reads of a Run entry


class CantStartAtLogin(OSError):
    """Why the app can't start at login from where it is."""


def appimage():
    """
    This app's AppImage, if it runs from one. Its runtime sets $APPIMAGE
    and $APPDIR (where it's mounted), but so does any other AppImage for
    the processes it starts (an editor's terminal, say): only one with
    this app's desktop file at the top is this app's.
    """
    path, appdir = os.environ.get("APPIMAGE"), os.environ.get("APPDIR")
    if not (path and appdir and os.path.isfile(path)):
        return None
    if not os.path.isfile(os.path.join(appdir, f"{PACK_ID}.desktop")):
        return None
    return path


def launcher():
    """The installers' launcher that started this app, if one did."""
    path = os.environ.get(LAUNCHER_ENV, "")
    return path if os.path.isabs(path) and os.path.isfile(path) else None


def installed():
    """Whether this is an installed app: an AppImage, the launcher's."""
    return bool(appimage()) or launcher() is not None


def read_only(path):
    try:
        return bool(os.statvfs(path).f_flag & os.ST_RDONLY)
    except (OSError, AttributeError):  # no statvfs on Windows
        return False


def bundle_of(path):
    """The .app holding a path, if any (macOS)."""
    while path and path != os.path.dirname(path):
        if path.endswith(".app"):
            return path
        path = os.path.dirname(path)
    return None


def bundle_executable(bundle):
    """What launchd runs for a bundle: the executable its Info.plist names."""
    with open(os.path.join(bundle, "Contents", "Info.plist"), "rb") as f:
        info = plistlib.load(f)
    name = info["CFBundleExecutable"]
    return os.path.join(bundle, "Contents", "MacOS", name), info.get(
        "CFBundleIdentifier"
    )


def launch_command():
    """
    (command, bundle id): how to start this app again, as it was started;
    the bundle's identifier on macOS, when it runs from one.
    """
    if sys.platform.startswith("linux") and appimage():
        return [appimage()], None
    if launcher():
        bundle = bundle_of(launcher()) if sys.platform == "darwin" else None
        if bundle is None:
            return [launcher()], None
        # A Mac app run from the Downloads folder or a disk image runs
        # from a random place, or one that's gone once it's ejected (but
        # an app on another disk is fine)
        if "/AppTranslocation/" in bundle or (
            bundle.startswith("/Volumes/") and read_only(bundle)
        ):
            raise CantStartAtLogin(
                "move Eyetek to the Applications folder, and start it "
                "from there"
            )
        executable, bundle_id = bundle_executable(bundle)
        return [executable], bundle_id
    exe = sys.executable
    if sys.platform == "win32":
        # No console window at login
        head, tail = os.path.split(exe)
        windowless = os.path.join(head, "pythonw.exe")
        if tail.lower() == "python.exe" and os.path.exists(windowless):
            exe = windowless
    return [exe, "-m", "eyetek_app"], None


# --- Linux -----------------------------------------------------------------


def desktop_path():
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser(
        "~/.config"
    )
    return os.path.join(config, "autostart", "eyetek.desktop")


DESKTOP_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def desktop_exec(command):
    """
    A desktop entry's Exec value: arguments with reserved characters
    quoted, then escaped as any of its strings are (the spec's two steps).
    """
    parts = []
    for arg in command:
        arg = arg.replace("%", "%%")
        if any(c in DESKTOP_RESERVED for c in arg) or not arg:
            for c in '\\"`$':
                arg = arg.replace(c, "\\" + c)
            arg = f'"{arg}"'
        parts.append(arg)
    return " ".join(parts).replace("\\", "\\\\")


def desktop_entry(command):
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={NAME}\n"
        "Comment=Webcam eye, head and gesture tracking\n"
        f"Exec={desktop_exec(command)}\n"
        "Terminal=false\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def desktop_enabled(path):
    """
    Whether the entry starts the app: desktops' startup settings turn it
    off in the file (Hidden, X-GNOME-Autostart-enabled), not by deleting it.
    """
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
        entry = parser["Desktop Entry"]
    except (configparser.Error, KeyError, UnicodeDecodeError):
        return False
    return (
        entry.get("Hidden", "false").strip().lower() != "true"
        and entry.get("X-GNOME-Autostart-enabled", "true").strip().lower()
        != "false"
    )


# --- macOS -----------------------------------------------------------------


def agent_path():
    return os.path.expanduser(f"~/Library/LaunchAgents/{APP_ID}.plist")


def launch_agent(command, bundle_id=None):
    agent = {
        "Label": APP_ID,
        "ProgramArguments": command,
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
        "LimitLoadToSessionType": "Aqua",  # the desktop, not ssh
    }
    if bundle_id:
        # System Settings' Login Items shows it as the app
        agent["AssociatedBundleIdentifiers"] = [bundle_id]
    return plistlib.dumps(agent)


# --- The system's ----------------------------------------------------------


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _key(path, access):
    import winreg

    return winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, access)


def _read_value(path):
    import winreg

    try:
        with _key(path, winreg.KEY_READ) as key:
            return winreg.QueryValueEx(key, NAME)[0]
    except OSError:
        return None


def _delete_value(path):
    import winreg

    try:
        with _key(path, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)
    except OSError:  # not there
        pass


def is_enabled():
    if sys.platform == "win32":
        if _read_value(RUN_KEY) is None:
            return False
        approved = _read_value(APPROVED_KEY)
        return not (
            isinstance(approved, bytes) and approved[:1] and approved[0] & 1
        )
    if sys.platform == "darwin":
        # It may be off in Login Items while the file stays: that's the
        # system's to show
        return os.path.exists(agent_path())
    return desktop_enabled(desktop_path())


def entry():
    """
    What starting at login takes, for this app as started now: the Run
    key's line (Windows), else the file's contents.
    """
    command, bundle_id = launch_command()
    command = command + LOGIN_ARGS
    if sys.platform == "win32":
        line = subprocess.list2cmdline(command)
        if len(line) > RUN_MAX:
            raise CantStartAtLogin(f"its path is too long: {line}")
        return line
    if sys.platform == "darwin":
        return launch_agent(command, bundle_id)
    return desktop_entry(command).encode()


def registered():
    """The entry there is, if any (as entry() gives it)."""
    if sys.platform == "win32":
        return _read_value(RUN_KEY)
    path = agent_path() if sys.platform == "darwin" else desktop_path()
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def enable():
    data = entry()
    if sys.platform == "win32":
        import winreg

        with _key(RUN_KEY, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, data)
        _delete_value(APPROVED_KEY)  # turned off in Task Manager before
    elif sys.platform == "darwin":
        _write(agent_path(), data)
    else:
        _write(desktop_path(), data)


def disable():
    if sys.platform == "win32":
        _delete_value(RUN_KEY)
        _delete_value(APPROVED_KEY)
    elif sys.platform == "darwin":
        _remove(agent_path())
    else:
        _remove(desktop_path())


def refresh():
    """
    If it's on, point it at this installed app as started now, if it
    moved. Written only then: not at each login, by the very program the
    entry starts.
    """
    if installed() and is_enabled() and registered() != entry():
        enable()
