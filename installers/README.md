# Installers

What installers start is the desktop app, `eyetek-app` (the entry point
`eyetek_app.cli:main`): a tray icon that runs the server and Eyetek Mouse
as child processes (see its package's modules). `installers/build.py`
builds the installer for the system it runs on, in `installers/out/Releases`:
a [Velopack](https://velopack.io) Setup.exe (Windows), `.pkg` (macOS) or
AppImage (Linux). The **Installers** workflow (`installers.yml`) runs it on
all three, then tries each installer as a user would
(`installers/smoke.py`): install, first run (with PyTorch for the CPU, as
runners have no GPU), the server answering, and quitting. On a release
tag, it then publishes the Setup.exe, `.pkg` and AppImage as the tag's
GitHub release, with the changelog's section for the version as its
notes.

To build one here, you need uv, Rust (`cargo`), the .NET SDK and
Velopack's `vpk` (`dotnet tool install -g vpk`), and the web app built:

```bash
just webui-build
python installers/build.py
```

What's in an installer:

- **PyApp's executable** (`eyetek-pyapp`), built by the script from
  [PyApp](https://ofek.dev/pyapp/)'s source. It embeds one wheel, merged
  from eyetek's, eyetek-client's, eyetek-mouse's and eyetek-app's
  (`installers/merge_wheels.py`, as PyApp embeds a single one; not the
  demo's),
  whose dependencies are pinned to `uv.lock`'s versions. On first
  run it installs Python and those dependencies into a hidden folder
  (`~/.local/share/pyapp`, `~/Library/Application Support/pyapp`,
  `%LOCALAPPDATA%\pyapp`), with uv's `--torch-backend auto`: PyTorch built
  for the machine's NVIDIA GPU and driver if it has one, else for its CPU.
  That's minutes, and gigabytes with CUDA, which uv downloads into
  `eyetek-app/uv-cache` there (kept: an update's setup reuses them).
- **The launcher** (`installers/launcher`, in Rust), the installed app's
  executable, in front of PyApp's. Velopack runs it with its install,
  update and uninstall arguments, which it handles (Velopack's own
  `VelopackApp`) and exits, before PyApp would start a download that
  Velopack kills after 30 s. Otherwise it starts PyApp's executable and
  waits for it, passing signals on: PyApp replaces itself with Python, and
  on macOS the process at the top is the one the permissions are asked
  for, the only one with the `.app`'s `Info.plist`. It puts its own path
  in `$EYETEK_LAUNCHER`, which **Start at login** registers
  (`autostart.launch_command`).
- **The setup window** (`installers/launcher/src/setup.rs`, with
  [egui](https://github.com/emilk/egui)): when PyApp's install isn't
  complete (the first run, after an update, after a setup that was
  stopped), the launcher runs PyApp's `self restore` in a process of its
  own, `eyetek --eyetek-setup`, whose window says what it's getting, how
  much so far, and for how long; or why it failed, with PyApp's output
  (also in `setup.log`). It marks the install complete (`.eyetek-ready`
  in it: PyApp only looks for the folder). Without a display or OpenGL,
  it runs without the window, and on Windows prints to a console instead.

Known gaps:

- After an update, launching the new version asks the old one, if it
  still runs, to open the web app: the update takes effect after Quit.
- Uninstalling leaves PyApp's folder (gigabytes, with uv's downloads):
  `eyetek-pyapp self remove` removes the install, not the downloads.
- On Windows the app installs into `%LOCALAPPDATA%\eyetek-app` (Velopack's
  pack id there; `eyetek` elsewhere). `%LOCALAPPDATA%\eyetek` would be
  Eyetek's data folder, as Windows ignores case, and uninstalling empties
  the install's folder.
- Nothing is signed yet: macOS and Windows warn before the first run
  (macOS: **System Settings → Privacy & Security → Open Anyway**;
  Windows: **More info → Run anyway**).

**macOS**

- `Info.plist` (`build.py`'s `info_plist`): `CFBundleIdentifier`
  `com.humaticlabs.eyetek` (the LaunchAgent's label, `autostart.APP_ID`),
  `NSCameraUsageDescription` (without it, the camera fails without a
  prompt), and `LSUIElement` (the app and the mouse also hide their Dock
  icons themselves, being Pythons with no bundle of their own).
- Unsigned, permissions belong to each build (see below): keep the native
  launcher byte for byte the same between releases, or sign with one
  self-signed certificate kept for CI.
- Started from Downloads or a disk image, the app runs from a random
  place: **Start at login** asks to move it to Applications first.

**Windows**

- Still to do: the server child in a Job Object (kill on close, and
  `TerminateJobObject` when it doesn't quit in time), so that killing it
  doesn't leave its workers holding the camera. On Linux and macOS each
  child leads a process group, which the app kills (`processes.py`). A
  venv's python.exe is a redirector whose children break away from jobs:
  start the base Python with `__PYVENV_LAUNCHER__`, as multiprocessing
  does.

**Linux**

- Velopack's AppImage doesn't add a menu entry: still to do, write
  `~/.local/share/applications/eyetek.desktop` (the app's Qt desktop file
  name is `eyetek`) and its icon, unless something else did.
- It's packed with the id `eyetek`: the app trusts `$APPIMAGE` only when
  `$APPDIR` has `eyetek.desktop` (`autostart.PACK_ID`), as other
  AppImages' processes have theirs.
- Velopack's AppImage runtime (AppImageKit's) needs libfuse2, which recent
  Ubuntu and Fedora don't install (`libfuse2t64` on Ubuntu 24.04).
- Qt 6.5 and later need libxcb-cursor0 under X11: the app tries Qt in
  another process first, and says what's missing in a notification.

## What Eyetek Mouse needs from a bundle

These notes are what the mouse needs, whatever runs it.

**Everywhere**

- The doctor runs two checks in a child process, so that a crash there
  doesn't take it down: Qt's start (`QT_PROBE` in `doctor.py`) and the
  accessibility finder (`probe()` in `platform/a11y.py`). Both run
  `sys.executable -c ...`, but in a frozen app `sys.executable` is the app
  itself, not Python. Give the app a hidden way to run them (e.g. a
  `--probe` argument that `cli.main` handles first), and point both at it.
- Include Qt's platform plugins (`xcb`, `cocoa`, `windows`, and
  `offscreen` for the tests) and its tray icon support. The mouse is a
  tray app: no window of its own in the Dock or the taskbar.

**macOS**

- Permissions belong to the app that runs the mouse: Terminal (or
  whatever runs `eyetek-mouse`) today, the bundle then. It needs two:
  Accessibility, to post events and read the AX tree (it asks with
  `CGRequestPostEventAccess` in `platform/macos.py`), and Screen
  Recording, for pixel snapping and the zoom (it asks with
  `CGRequestScreenCaptureAccess` in `ui/capture.py`).
- macOS ties those permissions to the bundle's identifier and signature:
  keep the identifier, and sign every build with the same identity, or
  users are asked again after each update (an ad-hoc signature changes
  with every build).
- Set `LSUIElement` in `Info.plist`: a menu bar app has no Dock icon.
- Include pyobjc's Quartz, ApplicationServices (HIServices), Cocoa and
  CoreFoundation.
- Screen grabs go through `QScreen.grabWindow`, which Qt 6.8 to 6.11 do
  with `CGDisplayCreateImageForRect`: obsolete since macOS 15, and
  reportedly gone in macOS 26. For macOS 26, the grab needs ScreenCaptureKit
  (`SCScreenshotManager`, macOS 14 and later), or a Qt that uses it.
- AX calls run on a thread of their own (`ThreadedFinder` in
  `platform/a11y.py`), each query in an autorelease pool: keep both if
  the threading changes.

**Windows**

- Don't declare DPI awareness in the app's manifest. Qt makes the process
  per-monitor DPI aware (v2) itself; when a manifest sets another mode
  first, Qt's call fails with only a warning, and every coordinate the
  mouse sends (SendInput) and reads (UI Automation) is off.
- To click into the windows of programs running as administrator, the app
  needs `uiAccess="true"` in its manifest, a trusted signature, and to be
  installed under Program Files.
- UI Automation is called through ctypes (`platform/a11y_uia.py`): there's
  nothing to bundle for it. The circle is left out of screen captures
  (`SetWindowDisplayAffinity`, Windows 10 version 2004 and later), which
  also hides it from screen recordings and shared screens.

**Linux**

- Under Wayland the pointer moves through `/dev/uinput`: install the udev
  rule from the [user guide](../docs/user-guide.md#set-up-your-computer) with the
  package.
- Sandboxes (Flatpak, Snap) get in the way: they block `/dev/uinput`; they
  give the app its own process numbers, so the X window's `_NET_WM_PID` no
  longer matches the applications on the accessibility bus (which
  `platform/a11y_atspi.py` relies on); and the app needs permission to talk
  to the accessibility bus (`org.a11y.Bus`). A plain package or an AppImage
  has none of these problems.
- jeepney (AT-SPI, notifications) and python-xlib (XTest) are pure
  Python.
- Install a desktop file named `eyetek-mouse.desktop`: notifications name
  it (`DESKTOP_ENTRY` in `ui/notify.py`), and GNOME calls their sender
  "Unknown" without it.

Started at login, the mouse has to run in the desktop session, not as a
service: the desktop app's **Start at login** does that (an XDG autostart
entry, a LaunchAgent, the registry's Run key).
