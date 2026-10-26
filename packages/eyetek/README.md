# Eyetek

Hands-free computer input from an ordinary webcam. Eyetek follows your head
and eyes to tell where on the screen you're looking, and recognizes facial
and body gestures that you teach it, like raised eyebrows, a wink, a smile,
a head tilt or a shrug.

It runs on your own computer as a small server, with a web app to set it up,
and streams what it sees to your apps as events. Screenshots, a demo video
and the full documentation are on
[GitHub](https://github.com/humatic/eyetek).


## Install

You need Python 3.12 or newer, and a webcam:

    pip install eyetek

Without an NVIDIA GPU, install PyTorch's CPU-only build first, for a much
smaller download:

    pip install torch --index-url https://download.pytorch.org/whl/cpu
    pip install eyetek

The `demo` extra adds a desktop demo app, with a keyboard you type on with
gaze and gestures:

    pip install "eyetek[demo]"

For the Raspberry Pi 5 and other details, see the
[installation guide](https://github.com/humatic/eyetek/blob/main/docs/installation.md).


## Quick start

    eyetek doctor          # check this machine's setup
    eyetek serve --open    # start Eyetek, and open its web app

In the web app, calibrate tracking, record and train the gestures you want,
and test them. Then use Eyetek from your app, e.g. in Python:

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

Other languages can use the same events over WebSocket or ZeroMQ.


## Documentation

- [User guide](https://github.com/humatic/eyetek/blob/main/docs/user-guide.md)
- [Command line](https://github.com/humatic/eyetek/blob/main/docs/cli.md)
- [Integration](https://github.com/humatic/eyetek/blob/main/docs/integration.md):
  events, the Python client, WebSocket, ZeroMQ, the HTTP API
- [Troubleshooting](https://github.com/humatic/eyetek/blob/main/docs/troubleshooting.md)
- [All documentation](https://github.com/humatic/eyetek/blob/main/docs/index.md)


## License

Apache License 2.0. Copyright 2026 Humatic Labs. Includes MediaPipe model
files from Google, also under the Apache License 2.0 (see `NOTICE`).
