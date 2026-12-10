# Installation

Eyetek is a Python program with a command, `eyetek`. Installing it gives
you the tracking server, its web app, and the Python client. To use
Eyetek rather than build on it, install the desktop app: it runs Eyetek
and Eyetek Mouse from an icon, with nothing to set up.

- [Requirements](#requirements)
- [Install the desktop app](#install-the-desktop-app)
- [Install from PyPI](#install-from-pypi)
- [Install from source](#install-from-source)
- [The demo app](#the-demo-app)
- [Eyetek Mouse](#eyetek-mouse)
- [Check your setup](#check-your-setup)
- [Where Eyetek keeps your data](#where-eyetek-keeps-your-data)
- [Update or uninstall](#update-or-uninstall)
- [On Windows](#on-windows)
- [Next steps](#next-steps)

On a Raspberry Pi 5, follow the [Raspberry Pi guide](raspberry-pi.md)
instead.


## Requirements

- **A webcam.** Any built-in or USB webcam works. Eyetek asks it for
  640×480 video. Place it at the top of your screen, facing you.
- **A supported computer.** Linux (x86-64), macOS (Apple Silicon),
  Windows (x64) or a Raspberry Pi 5. See [Status and
  roadmap](status.md#platforms) for every platform.
- **Python 3.12 or newer**, except for the desktop app, which brings its
  own. [uv](https://docs.astral.sh/uv/) installs it for you if needed.
- **On Linux, the EGL and OpenGL ES libraries,** which MediaPipe needs even
  without a GPU. Desktop installs have them; on a server or a minimal
  install, add them (Debian and Ubuntu: `sudo apt install libegl1
  libgles2`). Without them, no face or body is ever found.
- **Optionally, an NVIDIA GPU.** Eyetek uses it automatically when there is
  one, and the CPU otherwise.
- **Disk space**, mostly for PyTorch: a few gigabytes with NVIDIA GPU
  support, much less without.

<!-- Add measured requirements here (RAM, CPU), once known. -->


## Install the desktop app

Download the installer for your system from the [latest
release](https://github.com/humatic/eyetek/releases/latest):

- **Windows**: `eyetek-app-win-Setup.exe`. Run it. Windows may warn that it
  doesn't know the app: select **More info**, then **Run anyway**.
- **macOS**: the `.pkg`. Open it and follow its steps. If macOS won't
  open Eyetek, open **System Settings → Privacy & Security**, and select
  **Open Anyway**. Allow the camera when asked, and the Accessibility
  permission for Eyetek Mouse.
- **Linux**: `eyetek.AppImage`. Make it executable (`chmod +x
  eyetek.AppImage`) and run it. It needs libfuse2, which recent Ubuntu
  and Fedora don't install (Ubuntu 24.04: `sudo apt install libfuse2t64`).

The installers aren't signed yet, hence the warnings. On its first run,
the app downloads Python, PyTorch and the rest of what tracking needs,
built for your NVIDIA GPU if you have one. A window shows how it's going.
That takes a few minutes, and a few gigabytes with GPU support.

The app then puts an icon in the system tray (the menu bar on macOS),
starts Eyetek and Eyetek Mouse, and opens the web app in your browser. Its
menu opens the web app again, pauses or turns off the mouse, starts
Eyetek at login, and quits. Where the desktop has no tray (GNOME without
an extension), a small window holds the same controls. Continue with the
[user guide](user-guide.md).

The desktop app doesn't include the `eyetek` command or the demo app. For
those, install from PyPI as well.


## Install from PyPI

With [uv](https://docs.astral.sh/uv/), which also installs a suitable
Python, `eyetek` becomes a command you can run from anywhere. Install uv
with its installer, on macOS and Linux:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

or on Windows, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then install Eyetek:

```bash
uv tool install --torch-backend auto eyetek
```

`--torch-backend auto` installs the PyTorch build for your computer: with
NVIDIA GPU support if it has an NVIDIA GPU, else the much smaller CPU-only
build.

Or with pip, in a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install eyetek
```

With pip, install PyTorch first, in the build for your computer: [PyTorch's
installation page](https://pytorch.org/get-started/locally/) gives the
command. Otherwise pip installs PyPI's build, which includes NVIDIA GPU
support on Linux, a few gigabytes even without a GPU, but not on
Windows.


## Install from source

To run the latest, unreleased code, install from Eyetek's source code. You
need:

- [git](https://git-scm.com/), to download the code.
- [uv](https://docs.astral.sh/uv/), which installs Python and Eyetek's
  dependencies ([installing uv](#install-from-pypi)).

- [Node](https://nodejs.org/) 22 or newer, to build the web app.

Then:

```bash
git clone https://github.com/humatic/eyetek.git
cd eyetek
uv sync                       # Eyetek and its dependencies, in .venv
npm --prefix webui ci         # the web app's dependencies
npm --prefix webui run build  # build the web app
```

`uv sync` creates a *virtual environment* in `.venv`: a folder with its own
Python and packages, separate from the rest of your computer. To use the
`eyetek` command, activate it in each new terminal:

```bash
source .venv/bin/activate     # Windows: .venv\Scripts\activate
```

Or run single commands in it with `uv run`, e.g. `uv run eyetek serve`.

On Linux, `uv sync` downloads PyTorch with NVIDIA GPU support, which is
several gigabytes. A source install also includes [Eyetek
Mouse](#eyetek-mouse), the [demo app](#the-demo-app) and the development
tools.

Without the web app build, Eyetek still runs, but its address shows a
placeholder page instead of the web app. For working on Eyetek itself, see
[Development](development.md).


## The demo app

The desktop demo app, with an on-screen keyboard you type on with gaze and
gestures (`eyetek demo`), is a package of its own, `eyetek-demo`, as it
brings Qt, which Eyetek itself doesn't need.

Install it with `uv tool install --torch-backend auto eyetek --with
eyetek-demo`, or `pip install eyetek-demo`. A source install includes it.


## Eyetek Mouse

Eyetek Mouse (`eyetek mouse`), which moves the mouse pointer where you
point and clicks with your gestures, is a package of its own,
`eyetek-mouse`, as it brings Qt too. Install it with `uv tool install
--torch-backend auto eyetek --with eyetek-mouse`, or `pip install
eyetek-mouse`. A source
install includes it.

Moving the pointer needs no setup on Windows, or on Linux with X11. On
macOS, the app that runs it (e.g. Terminal) needs the Accessibility
permission; on Linux with Wayland, you need permission to write
`/dev/uinput`. `eyetek mouse doctor` says what's missing, and [Set up
your computer](user-guide.md#set-up-your-computer) in the user guide
has the steps.


## Check your setup

`eyetek doctor` checks everything Eyetek needs: Python, PyTorch and the
GPU, MediaPipe, the cameras, the data folder, calibrations and free ports.
It marks each line ✓, or says what's wrong.

It briefly opens the first camera to check that it delivers images, so
the camera's light may flash. `eyetek doctor --no-camera-test` skips that.

If something fails, see [Troubleshooting](troubleshooting.md).


## Where Eyetek keeps your data

Settings, calibrations, gesture models and recordings live in one folder:

| System | Folder |
|---|---|
| Linux | `~/.local/share/eyetek` (or `$XDG_DATA_HOME/eyetek`) |
| macOS | `~/Library/Application Support/Eyetek` |
| Windows | `%LOCALAPPDATA%\Eyetek` |

The `EYETEK_HOME` environment variable moves it, for example to keep
separate setups apart. Inside:

| Path | Contents |
|---|---|
| `settings.json` | What's known about the screen and cameras, extra cameras, startup, and the Default profile's camera, tracking mode, gestures, mouse settings and active models |
| `profiles/` | Each other [profile](user-guide.md#profiles)'s settings |
| `.instance-id` | This installation's ID, part of every camera's ID |
| `calib/` | Tracking calibrations, and the recordings they were made from |
| `gesture/` | Gesture models, and the gesture recordings they're trained on |
| `record/` | Other recordings (see [Recording data](integration.md#recording-data)) |

Recordings include webcam video. See [Your data](user-guide.md#your-data).

Apps that use Eyetek work with this data through its API, not these
files: see [Settings and data](integration.md#settings-and-data).

To move your data to another folder or computer, copy the whole folder,
including `.instance-id`. Without it, cameras get new IDs, and calibrations
and gesture models wouldn't find their camera.

Eyetek updates the settings files of older versions, and keeps a copy of
the old file (`settings.json.v3`, for example). A settings file from a
newer version stops it from starting (see
[Troubleshooting](troubleshooting.md#starting-eyetek)). To use two
versions on one computer, give each its own data folder.


## Update or uninstall

**The desktop app**: to update, quit it from its menu, then download and
run the newer installer. Your settings, calibrations and gesture models
are kept. To uninstall it, use **Settings → Apps** on Windows, move
**Eyetek** from Applications to the Trash on macOS, or delete the AppImage
on Linux. Uninstalling leaves the Python and PyTorch it downloaded (a few
gigabytes) in a `pyapp` folder: `%LOCALAPPDATA%\pyapp` on Windows,
`~/Library/Application Support/pyapp` on macOS, `~/.local/share/pyapp` on
Linux. Delete it to free that space.

**From PyPI**: `uv tool upgrade eyetek` or `pip install --upgrade eyetek`
to update; `uv tool uninstall eyetek` or `pip uninstall eyetek
eyetek-client` to uninstall.

**From source**: in the `eyetek` folder, get the latest code, then update
the environment and rebuild the web app:

```bash
git pull
uv sync
npm --prefix webui ci
npm --prefix webui run build
```

To uninstall, delete the `eyetek` folder.

Uninstalling leaves your data folder in place. Delete it to remove your
calibrations, gesture models and recordings too.


## On Windows

The commands in these docs are written for macOS and Linux shells. In
Windows PowerShell:

- **Virtual environments** activate with `.venv\Scripts\activate`, instead
  of `source .venv/bin/activate`.
- **Environment variables** are set before a command with `$env:`. For
  example, where the docs say `EYETEK_HOME=~/eyetek-test eyetek serve`,
  run:

    ```powershell
    $env:EYETEK_HOME = "$HOME\eyetek-test"; eyetek serve
    ```

  The variable stays set until you close the terminal.


## Next steps

- Start Eyetek and set it up: the [user guide](user-guide.md).
- Connect your own app: [Integration](integration.md).
