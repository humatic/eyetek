# Eyetek client

A small Python client for [Eyetek](https://github.com/humatic/eyetek), the
open-source eye, head and gesture tracking engine for hands-free apps. Eyetek
follows your head and eyes to tell where on the screen you're looking, and
recognizes gestures you teach it.

The client talks to a running Eyetek server over its HTTP and WebSocket
API. It doesn't need PyTorch, MediaPipe or OpenCV, so it suits apps that
only use Eyetek's events, on the same machine or another one. It comes
with the `eyetek` package, and installs on its own too (Python 3.10 or
newer):

```bash
pip install eyetek-client
```

**You also need a running Eyetek server**: `pip install eyetek` on the
computer with the camera, then `eyetek serve`. Use the same version of
both packages; they're released together.


## Events

```python
from eyetek_client import Eyetek

with Eyetek() as eyetek:  # http://127.0.0.1:8080, or $EYETEK_URL
    eyetek.start()  # start tracking with the server's saved settings
    for event in eyetek.events(["position", "gesture"]):
        if event.type == "position":
            x_cm, y_cm = event.mixed_pos  # from the screen's top-left corner
        elif event.type == "gesture":
            print(event.gesture, event.state)  # e.g. SMILE ACTIVE
```

Positions are in centimeters; [convert them to
pixels](https://github.com/humatic/eyetek/blob/main/docs/integration.md#positions-in-pixels) for your screen.

Events arrive as typed models (`PositionEvent`, `GestureEvent`, ...),
generated from the server's API schema.


## Control

```python
eyetek.status()  # what's running
eyetek.wait_until_running()  # after start(), until the camera delivers
eyetek.apply({"tracking": {"mode": "head"}})  # run another pipeline
eyetek.stop()
eyetek.update_settings({"gestures": {"enabled": True}})
eyetek.models("tracking")  # calibrations; "gesture" for gesture models
```

Errors raise `EyetekError` subclasses: `BadRequest`, `Unauthorized`,
`NotFound`, and `Busy` (e.g. while a calibration runs). For a server
started with `--public`, pass its token: `Eyetek(url, token=...)`, or set
`$EYETEK_TOKEN`.


## Asyncio

```python
import asyncio
from eyetek_client import AsyncEyetek


async def main():
    async with AsyncEyetek() as eyetek:
        async for event in eyetek.events(["gesture"]):
            print(event.gesture, event.state)


asyncio.run(main())
```


## Running Eyetek from your app

`serve()` starts `eyetek serve` as a child process (Eyetek must be
installed), and stops it on exit:

```python
from eyetek_client import serve

with serve("--start") as eyetek:
    for event in eyetek.events(["gesture"]):
        ...
```


## Sending data

`ingest()` sends on-screen targets and samples of external data streams,
which Eyetek records along with the camera data:

```python
with eyetek.ingest() as ingest:
    ingest.send_target(origin=(0, 0), coord=(640, 360))
    ingest.send_stream("heart_rate", [72.0])
```

The [integration guide](https://github.com/humatic/eyetek/blob/main/docs/integration.md) covers the events, the API and
recording in detail, and lists [every
method](https://github.com/humatic/eyetek/blob/main/docs/integration.md#python-client-reference).


## License

Apache License 2.0. Copyright 2026 Humatic Labs.
