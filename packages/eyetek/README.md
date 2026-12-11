# Eyetek

An open-source eye, head and gesture tracking engine for hands-free apps,
using an ordinary webcam. Eyetek follows your head and eyes to tell where
on the screen you're looking, and recognizes facial and body gestures that
you teach it, like raised eyebrows, a wink, a smile, a head tilt or a
shrug.

It runs on your own computer as a small server, with a web app to set it
up, and sends what it sees to your apps as events. Eyetek Mouse, a
desktop app of its own (`pip install eyetek-mouse`), moves the mouse
pointer where you point and clicks with your gestures. Typing is up to
apps built on Eyetek; the included demo keyboard shows how
([video](https://share.humaticlabs.com/site/videos/eyetek-keyboard-typing-1280x780.webm)).

Eyetek is beta software, still in development, and works on Linux,
macOS, Windows and the Raspberry Pi 5. Screenshots, platform support
and the full documentation are on
[GitHub](https://github.com/humatic/eyetek).


## Install

You need Python 3.12 or newer, and a webcam. With
[uv](https://docs.astral.sh/uv/), which also installs Python if needed:

```bash
uv tool install --torch-backend auto eyetek
```

`--torch-backend auto` installs the PyTorch build for your computer, with
or without NVIDIA GPU support. Or, with pip, in a virtual environment,
install [PyTorch](https://pytorch.org/get-started/locally/) first, then:

```bash
pip install eyetek
```

A desktop demo app, with a keyboard you type on with gaze and gestures, is
a package of its own: `pip install eyetek-demo`.

See the [installation guide](https://github.com/humatic/eyetek/blob/main/docs/installation.md)
for details, including the Raspberry Pi 5.


## Quick start

```bash
eyetek doctor          # check this machine's setup
eyetek serve --open    # start Eyetek, and open its web app
```

In the web app, calibrate tracking, record and train the gestures you want,
and test them. Then use Eyetek from your app, e.g. in Python:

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

Other languages can use the same events over WebSocket or ZeroMQ.


## Documentation

- [User guide](https://github.com/humatic/eyetek/blob/main/docs/user-guide.md)
- [Integration](https://github.com/humatic/eyetek/blob/main/docs/integration.md):
  events, positions in pixels, the Python client, WebSocket, ZeroMQ, the
  HTTP API
- [Status and roadmap](https://github.com/humatic/eyetek/blob/main/docs/status.md)
- [Troubleshooting](https://github.com/humatic/eyetek/blob/main/docs/troubleshooting.md)
- [All documentation](https://github.com/humatic/eyetek/blob/main/docs/index.md)


## License

Apache License 2.0. Copyright 2026 Humatic Labs. Includes MediaPipe model
files from Google, also under the Apache License 2.0 (see
[NOTICE](https://github.com/humatic/eyetek/blob/main/NOTICE)).
