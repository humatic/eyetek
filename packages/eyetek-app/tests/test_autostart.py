"""
Starting at login: the command registered (an AppImage only if it's this
app's, PyApp's executable, the executable inside a Mac app), the desktop
entry's quoting, and whether the system says it's on.
"""

import contextlib
import plistlib
import sys

import pytest

from eyetek_app import autostart
from eyetek_app.autostart import CantStartAtLogin


def parse_exec(value):
    """A desktop entry's Exec back into arguments: the spec's two steps."""
    text, chars = "", iter(value)
    for c in chars:  # the string's escapes (only \\ is written)
        text += next(chars) if c == "\\" else c
    args, arg, quoted, chars = [], None, False, iter(text)
    for c in chars:  # the quoting
        if quoted:
            if c == "\\":
                arg += next(chars)
            elif c == '"':
                quoted = False
            else:
                arg += c
        elif c == '"':
            quoted, arg = True, arg or ""
        elif c == " ":
            if arg is not None:
                args.append(arg)
            arg = None
        else:
            arg = (arg or "") + c
    if arg is not None:
        args.append(arg)
    return [arg.replace("%%", "%") for arg in args]


@pytest.mark.parametrize(
    "command",
    [
        ["/usr/bin/eyetek-app"],
        ["/home/me/My Apps/Eyetek.AppImage", "--login"],
        ['/opt/we"ird/$HOME/100%/back\\slash', "--login"],
    ],
)
def test_exec_round_trips(command):
    assert parse_exec(autostart.desktop_exec(command)) == command


def test_plain_arguments_arent_quoted():
    assert autostart.desktop_exec(["/usr/bin/a", "--login"]) == (
        "/usr/bin/a --login"
    )


@pytest.mark.skipif(sys.platform != "linux", reason="XDG autostart")
def test_linux_entry_on_and_off(app_dir, tmp_path):
    assert not autostart.is_enabled()
    autostart.enable()
    path = tmp_path / "config" / "autostart" / "eyetek.desktop"
    text = path.read_text()
    assert "Exec=" in text and "--login" in text
    assert autostart.is_enabled()

    # Turned off in the desktop's startup settings, the file kept
    path.write_text(
        text.replace("Autostart-enabled=true", "Autostart-enabled=false")
    )
    assert not autostart.is_enabled()
    path.write_text(text + "Hidden=true\n")
    assert not autostart.is_enabled()
    path.write_text("not an entry")
    assert not autostart.is_enabled()

    autostart.enable()
    autostart.refresh()
    assert autostart.is_enabled()
    autostart.disable()
    autostart.disable()  # twice is fine
    assert not autostart.is_enabled() and not path.exists()


def test_the_command_is_this_python_by_default(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert autostart.launch_command() == (
        [sys.executable, "-m", "eyetek_app"],
        None,
    )


def test_an_appimage_only_if_its_this_apps(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    image = tmp_path / "Eyetek.AppImage"
    image.write_text("")
    appdir = tmp_path / "mount"
    appdir.mkdir()
    # Inherited from another AppImage's process: no APPDIR of its own
    monkeypatch.setenv("APPIMAGE", str(image))
    assert autostart.launch_command()[0][0] == sys.executable
    monkeypatch.setenv("APPDIR", str(appdir))
    assert autostart.launch_command()[0][0] == sys.executable
    (appdir / "cursor.desktop").write_text("")  # another app's
    assert autostart.launch_command()[0][0] == sys.executable
    (appdir / "eyetek.desktop").write_text("")
    assert autostart.launch_command() == ([str(image)], None)


def test_the_launcher_passes_its_path(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("EYETEK_LAUNCHER", "launcher")  # not a path
    assert autostart.launch_command()[0][0] == sys.executable
    launcher = tmp_path / "eyetek"
    launcher.write_text("")
    monkeypatch.setenv("EYETEK_LAUNCHER", str(launcher))
    assert autostart.launch_command() == ([str(launcher)], None)


def make_bundle(root, name="Eyetek"):
    bundle = root / f"{name}.app"
    (bundle / "Contents" / "MacOS").mkdir(parents=True)
    (bundle / "Contents" / "Resources").mkdir()
    launcher = bundle / "Contents" / "MacOS" / "eyetek"
    launcher.write_text("")
    info = dict(CFBundleExecutable=name, CFBundleIdentifier="com.x.eyetek")
    (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    return bundle, launcher


def test_a_mac_app_starts_from_its_executable(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    bundle, launcher = make_bundle(tmp_path)
    monkeypatch.setenv("EYETEK_LAUNCHER", str(launcher))
    command, bundle_id = autostart.launch_command()
    assert command == [str(bundle / "Contents" / "MacOS" / "Eyetek")]
    assert bundle_id == "com.x.eyetek"

    agent = plistlib.loads(autostart.launch_agent(command, bundle_id))
    assert agent["ProgramArguments"] == command and agent["RunAtLoad"]
    assert agent["AssociatedBundleIdentifiers"] == ["com.x.eyetek"]
    assert "AssociatedBundleIdentifiers" not in plistlib.loads(
        autostart.launch_agent(command)
    )


def test_a_mac_app_on_a_disk_image_cant_start_at_login(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(autostart, "bundle_executable", lambda b: (b, None))
    bundle = "/Volumes/Eyetek/Eyetek.app"
    monkeypatch.setenv("EYETEK_LAUNCHER", bundle + "/Contents/MacOS/eyetek")
    monkeypatch.setattr(autostart.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(autostart, "read_only", lambda p: True)
    with pytest.raises(CantStartAtLogin):
        autostart.launch_command()
    monkeypatch.setattr(autostart, "read_only", lambda p: False)  # a disk
    assert autostart.launch_command() == ([bundle], None)


@pytest.mark.skipif(sys.platform != "linux", reason="XDG autostart")
def test_refreshed_only_by_an_installed_app_that_moved(monkeypatch, tmp_path):
    path = tmp_path / "config" / "autostart" / "eyetek.desktop"
    autostart.refresh()  # off: nothing
    assert not path.exists()
    autostart.enable()
    first = path.read_bytes()
    launcher = tmp_path / "eyetek"
    launcher.write_text("")
    monkeypatch.delenv("EYETEK_LAUNCHER", raising=False)  # run from source
    autostart.refresh()
    assert path.read_bytes() == first
    monkeypatch.setenv("EYETEK_LAUNCHER", str(launcher))  # the installed app
    autostart.refresh()
    assert str(launcher).encode() in path.read_bytes()
    writes = []
    monkeypatch.setattr(autostart, "_write", lambda *a: writes.append(a))
    autostart.refresh()  # the same: not written again
    assert writes == [] and autostart.registered() == autostart.entry()


@pytest.mark.skipif(sys.platform == "win32", reason="macOS's / paths")
def test_a_translocated_mac_app_cant_start_at_login(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    root = tmp_path / "AppTranslocation" / "1234" / "d"
    root.mkdir(parents=True)
    _, launcher = make_bundle(root)
    monkeypatch.setenv("EYETEK_LAUNCHER", str(launcher))
    with pytest.raises(CantStartAtLogin, match="Applications folder"):
        autostart.launch_command()


class FakeWinreg:
    """winreg's calls the module makes, on a dict."""

    HKEY_CURRENT_USER = "HKCU"
    KEY_READ = KEY_SET_VALUE = 0
    REG_SZ = 1

    def __init__(self):
        self.values = {}

    def OpenKey(self, root, path, reserved, access):
        return contextlib.nullcontext(path)  # the key is its path

    def QueryValueEx(self, path, name):
        try:
            return self.values[path, name], self.REG_SZ
        except KeyError:
            raise FileNotFoundError(name) from None

    def SetValueEx(self, path, name, reserved, kind, value):
        self.values[path, name] = value

    def DeleteValue(self, path, name):
        try:
            del self.values[path, name]
        except KeyError:
            raise FileNotFoundError(name) from None


@pytest.fixture
def winreg(monkeypatch):
    fake = FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", fake)
    monkeypatch.setattr(sys, "platform", "win32")
    return fake


def test_windows_run_entry(winreg, monkeypatch, tmp_path):
    exe = tmp_path / "My Apps" / "Eyetek.exe"
    exe.parent.mkdir()
    exe.write_text("")
    monkeypatch.setenv("EYETEK_LAUNCHER", str(exe))
    assert not autostart.is_enabled()
    autostart.enable()
    line = winreg.values[autostart.RUN_KEY, "Eyetek"]
    assert line == f'"{exe}" --login'
    assert autostart.is_enabled()

    # Turned off in Task Manager: the entry stays, flagged off
    winreg.values[autostart.APPROVED_KEY, "Eyetek"] = b"\x03" + b"\0" * 11
    assert not autostart.is_enabled()
    autostart.enable()  # turned on again: the flag goes
    assert autostart.is_enabled()
    winreg.values[autostart.APPROVED_KEY, "Eyetek"] = b"\x02" + b"\0" * 11
    assert autostart.is_enabled()

    autostart.disable()
    assert winreg.values == {}
    autostart.disable()


def test_windows_refuses_a_command_too_long(winreg, monkeypatch, tmp_path):
    exe = tmp_path / ("x" * 250) / "Eyetek.exe"
    exe.parent.mkdir()
    exe.write_text("")
    monkeypatch.setenv("EYETEK_LAUNCHER", str(exe))
    with pytest.raises(CantStartAtLogin, match="too long"):
        autostart.enable()
    assert winreg.values == {}


def test_windows_logs_in_without_a_console(winreg, monkeypatch, tmp_path):
    for name in ("python.exe", "pythonw.exe"):
        (tmp_path / name).write_text("")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    command, _ = autostart.launch_command()
    assert command == [str(tmp_path / "pythonw.exe"), "-m", "eyetek_app"]
