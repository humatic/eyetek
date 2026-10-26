# Installation

Eyetek is a Python package with a command-line program, `eyetek`. Installing
it gives you the tracking server, its web app, and the Python client.

- [Requirements](#requirements)
- [Install with pip](#install-with-pip)
- [Smaller install without a GPU](#smaller-install-without-a-gpu)
- [The demo app](#the-demo-app)
- [Install from source](#install-from-source)
- [Check your setup](#check-your-setup)
- [Where Eyetek keeps your data](#where-eyetek-keeps-your-data)
- [Update or uninstall](#update-or-uninstall)
- [Raspberry Pi 5](#raspberry-pi-5)


## Requirements

- **A webcam.** Any built-in or USB webcam works; Eyetek asks it for
  640×480 video. Place it at the top of your screen, facing you.
- **Python 3.12 or newer** (3.12, 3.13 or 3.14).
- **Linux, macOS or Windows.** Linux is the tested platform. macOS and
  Windows are expected to work, but aren't tested yet.
- **Optionally, an NVIDIA GPU** (with CUDA). Eyetek uses it automatically
  when there is one, and runs on the CPU otherwise.

Disk space is mostly PyTorch: a few gigabytes with GPU support, much less
without (see below).


## Install with pip

Install Eyetek into a virtual environment of its own:

```bash
python3 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install eyetek
```

> **Not on PyPI yet:** until Eyetek's first release, [install it from
> source](#install-from-source).

Or, with [uv](https://docs.astral.sh/uv/), install it as a tool, which puts
the `eyetek` command on your path:

```bash
uv tool install eyetek
```

Then check your setup and start Eyetek:

```bash
eyetek doctor
eyetek serve --open
```


## Smaller install without a GPU

On Linux, `pip install` brings PyTorch with NVIDIA GPU support, which is
several gigabytes. On a machine without an NVIDIA GPU, install PyTorch's
CPU-only build first:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install eyetek
```

With uv, `--torch-backend` picks the build:

```bash
uv tool install --torch-backend cpu eyetek
```

`--torch-backend auto` chooses the build that matches the machine's GPU,
if any.


## The demo app

The `demo` extra adds a desktop demo app built with Qt (PySide6), with an
on-screen keyboard you type on with gaze and gestures:

```bash
pip install "eyetek[demo]"
eyetek demo
```

It also lets Eyetek read your screen's physical size from the operating
system, which calibration uses to convert pixels into centimeters. Without
it, Eyetek assumes a standard density (96 pixels per inch).

The demo app is transitional: the [web app](user-guide.md) is replacing it.


## Install from source

To run the latest code, or before the first release:

```bash
git clone https://github.com/humatic/eyetek.git
cd eyetek
uv sync
```

`uv sync` creates `.venv/` with Eyetek and its development tools. Run
Eyetek inside it with `uv run`:

```bash
uv run eyetek serve --open
```

The web app isn't stored in the repository: it's built from `webui/`, which
needs [Node](https://nodejs.org/) (the version in `webui/.nvmrc`) and
[just](https://just.systems/). Build it once, and again after updating:

```bash
just webui-setup
just webui-build
```

Without it, Eyetek still runs, and its address shows a placeholder page
instead of the web app.

To install Eyetek elsewhere from source, build its packages (which includes
the web app) and install those:

```bash
just build
pip install dist/eyetek_client-*.whl dist/eyetek-*.whl
```

For working on Eyetek itself, see [Development](development.md).


## Check your setup

`eyetek doctor` checks everything Eyetek needs:

```console
$ eyetek doctor
Eyetek 0.6.0 on Linux-7.0.0-38-generic-x86_64-with-glibc2.39
✓ Python 3.12.3 /home/me/eyetek/.venv/bin/python
✓ PyTorch 2.14.1+cu130 CUDA: NVIDIA GeForce RTX 4060 Ti
✓ Model device: cuda
✓ MediaPipe 0.10.35 face model loads
✓ OpenCV 5.0.0
✓ Camera 0: HD Webcam C615 93adc8264c4a7a49
✓ PyAV 19.0.2 mpeg4 encoder available
✓ Data directory /home/me/.local/share/eyetek
! 0 tracking calibrations calibrate before tracking
✓ 0 gesture models
✓ Ports free HTTP 8080, ZMQ 15574+
✓ PySide6 6.12.0 demo available
All good
```

It briefly opens the first camera to check that it delivers images (its
light may flash). `eyetek doctor --no-camera-test` skips that. MediaPipe
prints a few log lines of its own while loading; they're harmless.

If something fails, see [Troubleshooting](troubleshooting.md).


## Where Eyetek keeps your data

Settings, calibrations, gesture models and recordings live in one folder:

| System | Folder |
|---|---|
| Linux | `~/.local/share/eyetek` (or `$XDG_DATA_HOME/eyetek`) |
| macOS | `~/Library/Application Support/Eyetek` |
| Windows | `%LOCALAPPDATA%\Eyetek` |

The `EYETEK_HOME` environment variable moves it, e.g. to keep separate
setups apart. Inside:

| Path | Contents |
|---|---|
| `settings.json` | Camera, tracking mode, gestures, and the active models |
| `.instance-id` | This installation's ID, part of every camera's ID |
| `calib/` | Tracking calibrations, and the recordings they were made from |
| `gesture/` | Gesture models, and the gesture recordings they're trained on |
| `record/` | Other recordings (see [Recording data](integration.md#recording-data)) |

Recordings include webcam video. See [Your data](user-guide.md#your-data).


## Update or uninstall

```bash
pip install --upgrade eyetek
```

To uninstall, remove the packages (or the virtual environment):

```bash
pip uninstall eyetek eyetek-client
```

Uninstalling leaves your data folder in place; delete it to remove your
calibrations, gesture models and recordings too.

To move your data to another folder or computer, copy the whole folder,
including `.instance-id`: cameras get new IDs without it, and calibrations
and gesture models wouldn't find their camera.


## Raspberry Pi 5

Eyetek runs on a Raspberry Pi 5, with two caveats:

- MediaPipe's ARM64 wheels need Python 3.12, while Raspberry Pi OS ships
  with Python 3.13. Install Python 3.12 alongside it (below).
- Newer MediaPipe versions aren't available for ARM64 yet (see
  [mediapipe#5965](https://github.com/google-ai-edge/mediapipe/issues/5965)),
  and the older one Eyetek uses there can hang now and then.

Install Python 3.12 with [pyenv](https://github.com/pyenv/pyenv):

```bash
curl -fsSL https://pyenv.run | bash

echo 'export PYENV_ROOT="$HOME/.pyenv"' >> ~/.bashrc
echo '[[ -d $PYENV_ROOT/bin ]] && export PATH="$PYENV_ROOT/bin:$PATH"' >> ~/.bashrc
echo 'eval "$(pyenv init - bash)"' >> ~/.bashrc

echo 'export PYENV_ROOT="$HOME/.pyenv"' >> ~/.profile
echo '[[ -d $PYENV_ROOT/bin ]] && export PATH="$PYENV_ROOT/bin:$PATH"' >> ~/.profile
echo 'eval "$(pyenv init - bash)"' >> ~/.profile

sudo apt update
sudo apt install -y libssl-dev zlib1g-dev libbz2-dev \
    libreadline-dev libsqlite3-dev llvm libncurses5-dev \
    libncursesw5-dev xz-utils tk-dev libgdbm-dev lzma tcl-dev \
    libxml2-dev libxmlsec1-dev libffi-dev liblzma-dev wget curl make \
    build-essential openssl

pyenv install 3.12
```

If `apt` can't install some of these, clearing its package lists may help
([details](https://forums.raspberrypi.com/viewtopic.php?t=334841)):

```bash
cd /var/lib/apt
sudo rm -r lists
sudo apt update
```

Then create the virtual environment with Python 3.12 (use the version pyenv
installed):

```bash
~/.pyenv/versions/3.12.13/bin/python3 -m venv .venv --system-site-packages
```
