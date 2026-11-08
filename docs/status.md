# Status and roadmap

Eyetek is alpha software. It works, and it's used in prototypes, but
expect rough edges, and changes before version 1.0. This page is the one
place that says what works where; the other pages link here rather than
repeating it. The [changelog](https://github.com/humatic/eyetek/blob/main/CHANGELOG.md)
lists what each release changed.

- [Platforms](#platforms)
- [Features](#features)
- [Stability](#stability)
- [Roadmap](#roadmap)


## Platforms

| Platform | Status | GPU acceleration | Notes |
|---|---|---|---|
| Linux, x86-64 | Tested | NVIDIA (CUDA) | Where Eyetek is developed |
| Linux, ARM64 (Raspberry Pi 5) | Tested | None | On the CPU, with MediaPipe 1.x. See [Raspberry Pi 5](raspberry-pi.md) |
| macOS, Apple Silicon | Tests pass | Not yet | Apple's GPU (`EYETEK_DEVICE=mps`) isn't validated |
| macOS, Intel | Not supported | | PyTorch no longer publishes builds for Intel Macs |
| Windows, x64 | Tests pass | NVIDIA (CUDA), untested | |
| Windows, ARM64 | Not supported | | PyTorch has no Windows ARM64 build on PyPI |

"Tested" means Eyetek is developed and used there, and its test suite
passes. "Tests pass" means its test suite passes there, on GitHub's
machines, but nobody has used Eyetek there with a real webcam yet.

<!-- Add a row's details, or change its status, as platforms are tested. -->


## Features

| Feature | Status |
|---|---|
| Gaze and head tracking, with one camera | Works |
| Gaze and head tracking, with several cameras combined | Works, each camera with its own calibration. Little tested with real webcams so far |
| Tracking calibration | Works |
| Body joystick: leaning moves the cursor (Body tracking mode), or offsets it (Body assist) | Experimental |
| Gesture recognition: 18 gestures, trained per user | Works |
| Web app for setup and testing | Works. English only; tested in Chrome |
| HTTP API, and events over WebSocket and ZeroMQ | Works; may change before 1.0 (see [Stability](#stability)) |
| Python client | Works; may change before 1.0 |
| Watching the cameras live, with face and body landmarks (Monitor page) | Works |
| Profiles: several people's settings on one computer | Works. Gesture recordings belong to the camera, not the profile |
| Recording video, landmarks, positions and external data | Works |
| Remote access (`eyetek serve --public`) | Works. The access token doesn't cover the ZeroMQ event stream, which anyone on the network can read (not write) |
| Several cameras at once | Works: any cameras can track, detect gestures, or both, and extra cameras can stream for watching and recording. Little tested with real webcams so far |
| Desktop demo app (Qt) | Transitional: its own package, `eyetek-demo`. The web app calibrates and records, and is replacing it |
| Starting at login | By hand, with your system's tools (see the [user guide](user-guide.md#start-eyetek-at-login)) |
| Moving the mouse pointer and clicking, with [Eyetek Mouse](user-guide.md#eyetek-mouse) | Experimental: its own package, `eyetek-mouse`. Tried on Linux with X11 only so far; Windows, macOS and Wayland are untested |
| Typing | Not included. Apps built on Eyetek do this |
| Install with `pip install eyetek` | Not yet: Eyetek isn't on PyPI yet |

<!-- Add features here as they land, with a link to their docs. -->


## Stability

During alpha:

- **One version for everything.** The `eyetek`, `eyetek-client` and
  `eyetek-mouse` packages are released together with the same version.
  Use the same version of each (`eyetek-mouse doctor` checks that the
  server's matches).
- **The API may change.** The HTTP API is versioned in its paths
  (`/api/v1`). Until 1.0, it and the event formats may still change
  between releases. The changelog lists such changes.
- **Internal formats aren't public.** Eyetek's internal ZeroMQ messages
  and its recordings' file layout may change without notice. Apps should
  use the HTTP API and the public events.


## Roadmap

Planned next:

- **A release on PyPI**, so that `pip install eyetek` works.
- **Trying macOS and Windows with real webcams**, and documenting
  starting Eyetek at login there.
- **Eyetek Mouse's next steps**: clicks that snap to the likeliest
  control within the circle, and zooming in to pick small ones (their
  settings are already on the web app's **Mouse** page), and trying it on
  Windows, macOS and Wayland.

<!-- Add planned work here; move it to the changelog when it ships. -->
