# Installation

Eyetek is a Python program with a command, `eyetek`. Installing it gives
you the tracking server, its web app, and the Python client.

- [Requirements](#requirements)
- [Install from source](#install-from-source)
- [Install from PyPI](#install-from-pypi)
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
- **A supported computer.** Linux is tested. On macOS (Apple Silicon)
  and Windows, Eyetek's tests pass, but it hasn't been used there with a
  real webcam yet. See [Status and roadmap](status.md#platforms) for
  every platform.
- **Python 3.12 or newer.** [uv](https://docs.astral.sh/uv/) installs it for
  you if needed.
- **On Linux, the EGL and OpenGL ES libraries,** which MediaPipe needs even
  without a GPU. Desktop installs have them; on a server or a minimal
  install, add them (Debian and Ubuntu: `sudo apt install libegl1
  libgles2`). Without them, no face or body is ever found.
- **Optionally, an NVIDIA GPU.** Eyetek uses it automatically when there is
  one, and the CPU otherwise.
- **Disk space**, mostly for PyTorch: a few gigabytes with NVIDIA GPU
  support, much less without.

<!-- Add measured requirements here (RAM, CPU), once known. -->


## Install from source

Eyetek isn't on PyPI yet, so for now it installs from its source code. You
need:

- [git](https://git-scm.com/), to download the code.
- [uv](https://docs.astral.sh/uv/), which installs Python and Eyetek's
  dependencies. Install it with its installer, on macOS and Linux:

    ```bash
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```

    or on Windows, in PowerShell:

    ```powershell
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    ```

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


## Install from PyPI

> **Not available yet:** these commands work once Eyetek is released on
> PyPI. Until then, [install from source](#install-from-source).

With [uv](https://docs.astral.sh/uv/), which also installs a suitable
Python, `eyetek` becomes a command you can run from anywhere:

```bash
uv tool install eyetek
```

On a computer without an NVIDIA GPU, choose PyTorch's much smaller
CPU-only build:

```bash
uv tool install --torch-backend cpu eyetek
```

Or with pip, in a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install eyetek
```

With pip, install PyTorch's CPU-only build first if you have no NVIDIA
GPU: `pip install torch --index-url https://download.pytorch.org/whl/cpu`.


## The demo app

The desktop demo app, with an on-screen keyboard you type on with gaze and
gestures (`eyetek demo`), is a package of its own, `eyetek-demo`, as it
brings Qt, which Eyetek itself doesn't need.

A source install includes it. From PyPI, install it with `pip install
eyetek-demo`, or `uv tool install eyetek --with eyetek-demo`.


## Eyetek Mouse

Eyetek Mouse (`eyetek mouse`), which moves the mouse pointer where you
point and clicks with your gestures, is a package of its own,
`eyetek-mouse`, as it brings Qt too. A source install includes it. From
PyPI, install it with `pip install eyetek-mouse`, or `uv tool install
eyetek --with eyetek-mouse`.

Moving the pointer needs no setup on Windows, or on Linux with X11. On
macOS, the app that runs it (e.g. Terminal) needs the Accessibility
permission; on Linux with Wayland, you need permission to write
`/dev/uinput`. `eyetek mouse doctor` says what's missing, and [Set up
your computer](user-guide.md#set-up-your-computer) in the user guide
has the steps.


## Check your setup

`eyetek doctor` checks everything Eyetek needs:

```console
$ eyetek doctor
Eyetek 0.7.0 on Linux-7.0.0-38-generic-x86_64-with-glibc2.39
✓ Python 3.12.3 /home/me/eyetek/.venv/bin/python
✓ PyTorch 2.14.1+cu130 CUDA: NVIDIA GeForce RTX 4060 Ti
✓ Model device: cuda
✓ MediaPipe 1.2.0 face model loads
✓ OpenCV 5.0.0
✓ Camera 0: HD Webcam C615 93adc8264c4a7a49
✓ PyAV 19.0.2 mpeg4 encoder available
✓ Data directory /home/me/.local/share/eyetek
! 0 tracking calibrations calibrate before tracking
✓ 0 gesture models
✓ Ports free HTTP 8080, ZMQ 15574+
✓ Demo app installed: eyetek demo
All good
```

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

Eyetek reads the settings and profile files of older versions, and updates
them when it saves. It keeps a copy of the old file for older versions of
Eyetek, named with the file's version (not Eyetek's): `settings.json.v3`,
for example. A settings or profile file from a newer version stops Eyetek
from starting, and is left as it is (see
[Troubleshooting](troubleshooting.md#starting-eyetek)). Eyetek 0.8.0 and
older don't check: they set such a file aside as invalid, and start with
the default settings. To use two versions on one computer, such as an
app's own Eyetek and another, give each its own data folder.


## Update or uninstall

**From source**: in the `eyetek` folder, get the latest code, then update
the environment and rebuild the web app:

```bash
git pull
uv sync
npm --prefix webui ci
npm --prefix webui run build
```

To uninstall, delete the `eyetek` folder.

**From PyPI**: `uv tool upgrade eyetek` or `pip install --upgrade eyetek`
to update; `uv tool uninstall eyetek` or `pip uninstall eyetek
eyetek-client` to uninstall.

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

Eyetek's tests pass on Windows, but it hasn't been used there with a
real webcam yet: see [Status and roadmap](status.md#platforms).


## Next steps

- Start Eyetek and set it up: the [user guide](user-guide.md).
- Connect your own app: [Integration](integration.md).
