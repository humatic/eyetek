<p align="center">
  <img src="docs/images/logo.svg" alt="Eyetek logo" width="88" height="88">
</p>

<h1 align="center">Eyetek</h1>

<p align="center">
  <b>Hands-free computer input from an ordinary webcam.</b><br>
  Point with your head and eyes. Act with a smile, a wink or a shrug.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/index.md">Documentation</a> ·
  <a href="https://share.humaticlabs.com/site/videos/eyetek-keyboard-typing-1280x780.webm">Watch a demo</a>
</p>

<!-- Badges (CI, coverage, PyPI, Python versions, license) go here once the
     repository is public: see MAINTAINING.md. -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/gestures-dark.png">
  <img src="docs/images/gestures.png" alt="Eyetek's web app: the gestures page, with trained gestures, a switch to report each one, and two new recordings waiting to be trained">
</picture>


## What is Eyetek?

Eyetek turns the webcam you already have into a hands-free input device.
It follows your head and eyes to tell where on the screen you're looking,
and recognizes facial and body gestures that you teach it, like raised
eyebrows, a wink, a smile, a head tilt or a shrug.

It's made for people who can't easily use a mouse, keyboard or
touchscreen, so they can navigate and communicate with only their eyes,
head and face; and for developers and researchers building software that
responds to gaze and gestures. It needs no special hardware, and runs
entirely on your own computer.

Eyetek is the engine: it does the tracking, and apps decide what a glance
or a gesture does. In [this video](https://share.humaticlabs.com/site/videos/eyetek-keyboard-typing-1280x780.webm),
an on-screen keyboard built on it types a sentence with gaze and gestures
alone. The story behind it: [Transform Gestures into Voice with
Webcam-Powered Assistive Communication](https://humaticlabs.com/projects/gesture-to-voice/).


## Features

- **Gaze and head tracking**: estimates where you point on the screen from
  your eyes, your head, or both, for every video frame. A short
  calibration fits it to your camera and seat.
- **18 gestures, trained on you**: eyebrows, blinks and winks, smiles,
  smirks, puckers, head turns, nods and tilts, and shoulder shrugs. Each
  takes about half a minute to record, and one training covers them all.
- **A web app to set it all up**: calibrate, teach gestures, and test
  everything in your browser, with large, clear controls, in light or dark.
- **Private**: everything runs on your computer. Video is never uploaded,
  and no internet connection is needed.
- **Ordinary hardware**: any webcam will do. Eyetek uses an NVIDIA GPU when
  there is one, and the CPU otherwise; it runs on a Raspberry Pi 5 too.
- **Made to build on**: events over WebSocket and ZeroMQ, an HTTP API with
  an OpenAPI schema, and a Python client.
- **Recording for research**: records video, face and body landmarks,
  positions, and your own data streams, all time-aligned.

### Coming soon

- **Multi-camera setups**: several webcams at once, combined for steadier
  tracking, or one for tracking and another for gestures. Mostly supported
  already, but largely untested.
- **Tested on macOS and Windows**: Eyetek is developed and tested on Linux.
  It's expected to work on macOS and Windows, but isn't tested there yet.


## Install

You need Python 3.12 or newer, and a webcam.

```bash
pip install eyetek
```

> **Not on PyPI yet:** until Eyetek's first release, [install it from
> source](docs/installation.md#install-from-source).

No NVIDIA GPU? A [much smaller CPU-only
install](docs/installation.md#smaller-install-without-a-gpu) is enough.
For a Raspberry Pi 5, see [these notes](docs/installation.md#raspberry-pi-5).

Then check that everything works:

```bash
eyetek doctor
```


## Quick start

1. **Start Eyetek**, and open its web app:

    ```bash
    eyetek serve --open
    ```

2. **Calibrate**: on the **Tracking** page, select **New calibration**, and
   look at the cross in each corner of the screen until its circle
   shrinks.
3. **Try it**: **Test tracking** shows a bubble that follows your gaze.
4. **Teach it gestures**: on the **Gestures** page, record the gestures
   you want, then select **Train model**.
5. **Connect your app** ([see below](#use-it-from-your-app)), and keep
   Eyetek running while you use it.

The [user guide](docs/user-guide.md) explains every step, with tips for
good results.

### Common tasks

| To | Do this |
|---|---|
| Start tracking when Eyetek starts | `eyetek serve --start`, or **System → Start tracking with the server** |
| Steer with only your head, or only your eyes | **Tracking → Mode** |
| Steady a jittery cursor | **Tracking → Steadiness** |
| See what's running | `eyetek status` |
| Use Eyetek from another computer | `eyetek serve --public` ([read this first](docs/integration.md#security-and-remote-access)) |
| Keep separate setups | `EYETEK_HOME=~/eyetek-other eyetek serve` |

### Use it from your app

In Python, with the client that comes with Eyetek (or on its own: `pip
install eyetek-client`):

```python
from eyetek_client import Eyetek

with Eyetek() as eyetek:
    eyetek.start()  # start tracking with your saved settings
    for event in eyetek.events(["position", "gesture"]):
        if event.type == "position":
            x, y = event.mixed_pos  # cm from the screen's top-left corner
        elif event.state == "ACTIVE":
            print("Gesture:", event.gesture)
```

From any other language, the same events stream as JSON over WebSocket,
at `ws://127.0.0.1:8080/api/v1/events`, and over ZeroMQ, at
`tcp://127.0.0.1:15578`. See [Integration](docs/integration.md).


## Screenshots

| | |
|---|---|
| ![The tracking page](docs/images/tracking.png) | ![The overview page](docs/images/overview.png) |
| **Tracking**: what moves the cursor, and your calibrations | **Overview**: what's running, and what needs attention |
| ![Testing tracking](docs/images/tracking-test.png) | ![Testing gestures](docs/images/gesture-test.png) |
| **Testing tracking**: steer a bubble onto targets | **Testing gestures**: tiles light up as you make them |


## How it works

For every video frame, Eyetek finds your face and shoulders with Google's
[MediaPipe](https://ai.google.dev/edge/mediapipe), and its own neural
network estimates where your eyes and head point on the screen. Your
calibration fits that to your seat, and your recordings teach it your
gestures. What it finds streams to apps as events.
[Architecture](docs/architecture.md) has the details.


## Documentation

| Guide | Covers |
|---|---|
| [Installation](docs/installation.md) | Requirements, GPU or CPU, installing from source, Raspberry Pi |
| [User guide](docs/user-guide.md) | The web app, calibration, gestures, tips, your data |
| [Troubleshooting](docs/troubleshooting.md) | What to do when something doesn't work |
| [Command line](docs/cli.md) | Every `eyetek` command and environment variable |
| [FAQ](docs/faq.md) | What Eyetek is and isn't, privacy, accuracy, hardware |
| [Integration](docs/integration.md) | Events, the Python client, WebSocket, ZeroMQ, the HTTP API, recording |
| [Architecture](docs/architecture.md) | How Eyetek works inside |
| [Development](docs/development.md) | Setting up, testing and contributing |
| [Repository and builds](docs/repository.md) | Layout, packaging, versions, CI |


## Status

Eyetek is alpha software: it works, but expect rough edges, and changes to
its API before version 1.0.


## Contributing

Bug reports, ideas and pull requests are welcome. For larger changes,
please open an issue first to talk it over. [Development](docs/development.md)
explains how to set up, test and submit changes; maintainers will find
the repository's setup in [MAINTAINING.md](MAINTAINING.md).


## Acknowledgements

Eyetek builds on [MediaPipe](https://ai.google.dev/edge/mediapipe),
[PyTorch](https://pytorch.org/), [OpenCV](https://opencv.org/),
[ZeroMQ](https://zeromq.org/), [FastAPI](https://fastapi.tiangolo.com/),
[PyAV](https://github.com/PyAV-Org/PyAV) and FFmpeg, and, for its web app,
[React](https://react.dev/), [Vite](https://vite.dev/),
[Tailwind CSS](https://tailwindcss.com/), [shadcn/ui](https://ui.shadcn.com/)
and the [Inter](https://rsms.me/inter/) typeface.


## Author and contact

Eyetek is made by Robert Taylor at [Humatic Labs](https://humaticlabs.com).

- Questions and ideas: [hello@humaticlabs.com](mailto:hello@humaticlabs.com)
- Bugs and feature requests: [GitHub issues](https://github.com/humatic/eyetek/issues)


## License

Eyetek is licensed under the [Apache License 2.0](LICENSE). Copyright 2026
Humatic Labs. It includes MediaPipe model files from Google, also under the
Apache License 2.0; see [NOTICE](NOTICE).
