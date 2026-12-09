<p align="center">
  <img src="docs/images/logo.svg" alt="Eyetek logo" width="88" height="88">
</p>

<h1 align="center">Eyetek</h1>

<p align="center">
  <b>An open-source eye, head and gesture tracking engine for hands-free apps, using an ordinary webcam.</b><br>
  Point with your head and eyes. Act with a smile, a wink or a shrug.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/index.md">Documentation</a> ·
  <a href="https://share.humaticlabs.com/site/videos/eyetek-keyboard-typing-1280x780.webm">Watch a demo</a>
</p>

<p align="center">
  <a href="https://github.com/humatic/eyetek/actions/workflows/ci.yml?query=branch%3Amain"><img src="https://github.com/humatic/eyetek/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/humatic/eyetek" alt="License: Apache 2.0"></a>
</p>

<!-- More badges (coverage, PyPI version, Python versions) once there's a
     PyPI release and coverage reporting: see MAINTAINING.md. -->

<!-- Hero: to be replaced by a short video or GIF of Eyetek in use. -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/gestures-dark.png">
  <img src="docs/images/gestures.png" alt="Eyetek's web app: the gestures page, with trained gestures, a switch to report each one, and two new recordings waiting to be trained">
</picture>


## At a glance

- **What it does:** Eyetek watches you through a webcam. It reports where
  on the screen you're pointing with your head and eyes, and which of the
  gestures you've taught it you make. It sends both to apps as events.
- **The mouse pointer:** Eyetek Mouse, which comes with Eyetek, moves
  your mouse pointer where you point, and clicks when you make a gesture
  (experimental).
- **What it doesn't do yet:** type, or work directly with assistive
  communication (AAC) software. Apps built on Eyetek do that. The included
  demo keyboard shows how.
- **Who it's for today:** developers and researchers who build hands-free
  and gaze-driven software, and the people who use what they build.

It's free, open source, and runs entirely on your own computer.


## Choose your path

- **Try it:** [install](#install), follow the [quick start](#quick-start),
  then try the demo keyboard.
- **Build with it:** [use it from your app](#use-it-from-your-app), then
  read the [integration guide](docs/integration.md).
- **Evaluate it:** the [FAQ](docs/faq.md), [status and
  roadmap](docs/status.md), and [your data](docs/user-guide.md#your-data).
- **Contribute:** [contributing](CONTRIBUTING.md),
  [development](docs/development.md) and [architecture](docs/architecture.md).


## Features

- **Webcam eye and head tracking**: estimates where you point on the
  screen from your eyes, your head, or both, for every video frame. A
  short calibration fits it to your camera and seat.
- **Facial and body gesture recognition, trained on you**: 18 gestures,
  including eyebrows, blinks and winks, smiles, smirks, puckers, head
  turns, nods and tilts, and shoulder shrugs. Each takes about half a
  minute to record, and one training covers them all.
- **Eyetek Mouse** (experimental): moves your mouse pointer where you
  point, and clicks, drags and scrolls with your gestures. A circle on the
  screen shows where you point.
- **A web app to set it up**: calibrate, teach gestures, and test
  everything in your browser, with large, clear controls, in light or dark.
- **Private**: video is processed on your computer and never uploaded. No
  internet connection is needed.
- **Ordinary hardware**: any webcam will do. Eyetek uses an NVIDIA GPU when
  there is one, and the CPU otherwise.
- **Made to build on**: events over WebSocket and ZeroMQ, an HTTP API with
  an OpenAPI schema, and a Python client.
- **Live monitoring**: watch every camera, with the face and body
  landmarks Eyetek finds drawn over the video.
- **Recording for research**: records video, face and body landmarks,
  positions, and your own data streams, all time-aligned.

Planned next: a PyPI release, trying macOS and Windows with real
webcams, and clicks that snap to the likeliest control in Eyetek Mouse.
See [Status and roadmap](docs/status.md).


## Platforms

| Platform | Status |
|---|---|
| Linux (x86-64) | Tested |
| Raspberry Pi 5 | Tested (CPU only) |
| macOS (Apple Silicon), Windows (x64) | Tests pass; not yet tried with a webcam |
| macOS (Intel), Windows (ARM64) | Not supported |

Eyetek Mouse has only been tried on Linux with X11 so far. Details in
[Status and roadmap](docs/status.md#platforms).


## Install

Eyetek isn't on PyPI yet, so for now it installs from source. You need
[git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/), and
[Node](https://nodejs.org/) 22 or newer (to build the web app). uv installs
a suitable Python by itself.

```bash
git clone https://github.com/humatic/eyetek.git
cd eyetek
uv sync                       # Eyetek and its dependencies, in .venv
npm --prefix webui ci         # the web app's dependencies
npm --prefix webui run build  # build the web app
source .venv/bin/activate     # Windows: .venv\Scripts\activate
eyetek doctor                 # check that everything works
```

On Linux, this downloads PyTorch with NVIDIA GPU support, which is several
gigabytes. See [Installation](docs/installation.md) for details, and the
[Raspberry Pi 5](docs/raspberry-pi.md) guide.

<!-- After the PyPI release, lead with `uv tool install eyetek` (with
     `--torch-backend cpu` for computers without an NVIDIA GPU) and
     `pip install eyetek`, and move the source install to the docs. -->


## Quick start

1. **Start Eyetek**, and open its web app:

    ```bash
    eyetek serve --open
    ```

2. **Calibrate**: on the **Tracking** page, select **New calibration**.
   Look at the cross in each corner of the screen until its circle
   shrinks.
3. **Try it**: **Test tracking** shows a bubble that follows your gaze.
4. **Teach it gestures**: on the **Gestures** page, record the gestures
   you want. Then select **Train model**.
5. **Next:**
    - **Developers:** [use it from your app](#use-it-from-your-app).
    - **Everyone else:** try the demo keyboard. Stop `eyetek serve` with
      Ctrl+C, then run `eyetek demo`.
    - **To move the mouse pointer:** with `eyetek serve` still running,
      run `eyetek mouse`. The **Mouse** page chooses which gesture clicks
      (Pucker, to start with).

The [user guide](docs/user-guide.md) explains every step, with tips for
good results.

### Common tasks

| To | Do this |
|---|---|
| Start tracking when Eyetek starts | `eyetek serve --start`, or **System → Start tracking with the server** |
| Start Eyetek when you log in | See [Start Eyetek at login](docs/user-guide.md#start-eyetek-at-login) |
| Move the mouse pointer and click | Run `eyetek mouse`, and set it up on the **Mouse** page ([Eyetek Mouse](docs/user-guide.md#eyetek-mouse)) |
| Steer with only your head, or only your eyes | **Tracking → Mode** |
| Steady a jittery position | **Tracking → Steadiness** |
| See what the cameras see, with landmarks | **Monitor** |
| Record the cameras for research | **Monitor → Recording** |
| Share the computer between people, each with their own settings | The profile menu in the header, and **System → Profiles** |
| See what's running | `eyetek status` |
| Use Eyetek from another computer | `eyetek serve --public` ([read this first](docs/integration.md#security-and-remote-access)) |


## Use it from your app

In Python, with the client that comes with Eyetek:

```python
from eyetek_client import Eyetek

with Eyetek() as eyetek:
    eyetek.start()  # start tracking with your saved settings
    for event in eyetek.events(["position", "gesture"]):
        if event.type == "position":
            x_cm, y_cm = event.mixed_pos  # from the screen's top-left corner
        elif event.type == "gesture":
            print(event.gesture, event.state)  # e.g. SMILE ACTIVE
```

Positions are in centimeters; [convert them to
pixels](docs/integration.md#positions-in-pixels) for your screen. Other
languages get the same events as JSON over WebSocket
(`ws://127.0.0.1:8080/api/v1/events`) or ZeroMQ (`tcp://127.0.0.1:15578`).
Web pages served from elsewhere [can't connect
directly](docs/integration.md#browser-apps). See the [integration
guide](docs/integration.md).


## Screenshots

| | |
|---|---|
| ![The tracking page](docs/images/tracking.png) | ![The overview page](docs/images/overview.png) |
| **Tracking**: what moves the position, and your calibrations | **Overview**: what's running, and what needs attention |


## How it works

```mermaid
flowchart LR
    webcam([Webcam]) --> landmarks["Face and body landmarks<br/>(MediaPipe)"]
    landmarks --> models["Eyetek's models<br/>(gaze, gestures)"]
    models --> events["Events:<br/>positions, gestures"]
    events --> apps([Apps])
```

For every video frame, Eyetek finds your face and shoulders with Google's
[MediaPipe](https://ai.google.dev/edge/mediapipe). Its own neural network
then estimates where your eyes and head point on the screen. Your
calibration fits that to your seat, and your recordings teach it your
gestures. [Architecture](docs/architecture.md) has the details.

<!-- How it compares: a short summary of docs/comparison.md, once written. -->


## Documentation

| Guide | Covers |
|---|---|
| [Installation](docs/installation.md) | Requirements, installing, your data folder |
| [User guide](docs/user-guide.md) | The web app, calibration, gestures, Eyetek Mouse, starting at login, tips |
| [FAQ](docs/faq.md) | What Eyetek is and isn't, privacy, accuracy, hardware |
| [Status and roadmap](docs/status.md) | Platforms, what works, stability, plans |
| [Troubleshooting](docs/troubleshooting.md) | What to do when something doesn't work |
| [Command line](docs/cli.md) | Every `eyetek` command and environment variable |
| [Integration](docs/integration.md) | Events, pixels, the Python client, WebSocket, ZeroMQ, the HTTP API |
| [Architecture](docs/architecture.md) | How Eyetek works inside |
| [Development](docs/development.md) | Setting up, testing and contributing |
| [Glossary](docs/glossary.md) | The terms these docs use |

All of it starts at the [documentation index](docs/index.md).


## Status and roadmap

Eyetek is alpha software. It works, but expect rough edges, and changes
to its API before version 1.0. [Status and roadmap](docs/status.md) says
what works on which platform and what's planned. The
[changelog](CHANGELOG.md) lists what each release changed.


## Contributing

Bug reports, ideas and pull requests are welcome. Please read
[CONTRIBUTING.md](CONTRIBUTING.md) first: pull requests go to the `dev`
branch.

<!-- Citing: add a CITATION.cff and a short "Citing Eyetek" section. -->


## Acknowledgements

Eyetek builds on [MediaPipe](https://ai.google.dev/edge/mediapipe),
[PyTorch](https://pytorch.org/), [OpenCV](https://opencv.org/),
[ZeroMQ](https://zeromq.org/), [FastAPI](https://fastapi.tiangolo.com/),
[PyAV](https://github.com/PyAV-Org/PyAV) and FFmpeg. Its web app uses
[React](https://react.dev/), [Vite](https://vite.dev/),
[Tailwind CSS](https://tailwindcss.com/), [shadcn/ui](https://ui.shadcn.com/)
and the [Inter](https://rsms.me/inter/) typeface.


## Author and contact

Eyetek is made by Robert Taylor at [Humatic Labs](https://humaticlabs.com).
The story behind it: [Transform Gestures into Voice with Webcam-Powered
Assistive Communication](https://humaticlabs.com/projects/gesture-to-voice/).

- Questions and ideas: [hello@humaticlabs.com](mailto:hello@humaticlabs.com)
- Bugs and feature requests: [GitHub issues](https://github.com/humatic/eyetek/issues)


## License

Eyetek is licensed under the [Apache License 2.0](LICENSE). Copyright 2026
Humatic Labs. It includes MediaPipe model files from Google, also under the
Apache License 2.0; see [NOTICE](NOTICE).
