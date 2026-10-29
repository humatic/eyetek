# Integration

How apps use Eyetek: receiving gaze positions and gestures, controlling
tracking, and recording data. Eyetek runs as a local server (`eyetek
serve`); apps talk to it over HTTP, WebSocket or ZeroMQ, from any language.

- [Choosing a connection](#choosing-a-connection)
- [Browser apps](#browser-apps)
- [Events](#events)
- [Positions in pixels](#positions-in-pixels)
- [Gesture names](#gesture-names)
- [Python client](#python-client)
- [Settings and data](#settings-and-data)
- [Python client reference](#python-client-reference)
- [WebSocket](#websocket)
- [ZeroMQ](#zeromq)
- [Live video](#live-video)
- [HTTP API](#http-api)
- [Recording data](#recording-data)
- [Custom calibration screens](#custom-calibration-screens)
- [Security and remote access](#security-and-remote-access)


## Choosing a connection

| Connection | Best for | Address |
|---|---|---|
| [Python client](#python-client) | Python apps | `eyetek_client.Eyetek()` |
| [WebSocket](#websocket) | Events in any language; the web app uses it | `ws://127.0.0.1:8080/api/v1/events` |
| [ZeroMQ](#zeromq) | Native apps that already use ZeroMQ | `tcp://127.0.0.1:15578` |
| [HTTP API](#http-api) | Controlling Eyetek: tracking, settings, models | `http://127.0.0.1:8080/api/v1` |

Events are the same JSON messages over all three event connections. Web
pages are the exception to "any language": see [Browser apps](#browser-apps)
first.


## Browser apps

A web page that isn't served by Eyetek itself can't use Eyetek's API or
event stream. Browsers tell the server which site a request comes from,
and Eyetek refuses every site but its own web app. This stops any website
you visit from reading your gaze or controlling your camera (see
[Security](#security-and-remote-access)).

Programs outside a browser aren't affected: Python, Node, C#, Unity and
other native apps connect as described below. For a web page, the options
today are:

- **A small relay**: a local program (e.g. in Python or Node) that receives
  Eyetek's events and passes them on to your page, through a server your
  page is allowed to use.
- **A desktop wrapper**: run your web app in a desktop shell whose native
  side connects to Eyetek.

<!-- If an option to allow more origins is added (e.g. `eyetek serve
     --allow-origin URL`), document it here. -->


## Events

| Type | Sent | Contents |
|---|---|---|
| `position` | For every frame, while tracking | Where on the screen the user points |
| `gesture` | When a gesture starts or ends | The gesture's name, and `ACTIVE` or `INACTIVE` |
| `raw_gesture` | For every frame, per trained gesture | How likely the gesture is right now, from 0 to 1 |
| `raw_position` | For every frame, per camera | One camera's estimates, before combining cameras |
| `target` | When an app sends one | An on-screen target (e.g. during calibration) |
| `stream` | When an app sends one | A sample of an external data stream |
| `status` | When the server's state changes | Tracking, recording, session and job status |
| `job` | As training jobs progress | A job's progress and result |

A position event:

```json
{
  "type": "position",
  "timestamp": 1792966847587,
  "mixed_pos": [21.4, 13.8],
  "mixed_var": [0.21, 0.17],
  "eye_l_pos": [20.9, 14.1], "eye_l_var": [0.62, 0.55],
  "eye_r_pos": [21.2, 13.5], "eye_r_var": [0.58, 0.51],
  "head_pos": [21.6, 13.9], "head_var": [0.35, 0.29]
}
```

- **`mixed_pos` is the position to use**: the left eye, right eye and head
  estimates combined according to the tracking mode, and smoothed.
- Positions are in **centimeters from the screen's top-left corner**, with
  y pointing down. To get pixels, multiply by the screen's pixels per
  centimeter. `POST /api/v1/screen` returns the density Eyetek uses
  (`pxPerCm`); calibration used the same one.
- `*_var` are the estimates' variances (cm²); lower means more confident.
- Timestamps are milliseconds since the Unix epoch: when the camera
  captured the frame.

**How often**: Eyetek sends a `position` (and the raw events) for each
camera frame it processes. That's up to the camera's frame rate, which
Eyetek asks to be 30 per second. When the computer is busy, MediaPipe may
skip frames.

**When the face is lost**: while the camera can't see a face, Eyetek sends
no `position` events at all; no event says the face was lost. To show a
"tracking lost" state, treat a gap without positions as lost. Eyetek's own
calibration screens use one second.

A gesture event:

```json
{"type": "gesture", "timestamp": 1792966848120, "gesture": "SMILE", "state": "ACTIVE"}
```

A gesture becomes `ACTIVE` once it has been likely for a short moment, and
`INACTIVE` when it ends. Only the gestures chosen to be reported (see
[Gestures](user-guide.md#gestures)) are sent. Their names are listed
[below](#gesture-names), and by `GET /api/v1/meta`.

The full schemas of all events are in the API schema
([`api/openapi.json`](https://github.com/humatic/eyetek/blob/main/api/openapi.json)), e.g. `PositionEvent` and
`GestureEvent`.


## Positions in pixels

Positions are in centimeters from the top-left corner of the screen
tracking was calibrated on, with y pointing down. To place something on
the screen, convert them to your app's pixels with the screen's density:

```bash
curl -X POST http://127.0.0.1:8080/api/v1/screen \
     -H "Content-Type: application/json" \
     -d '{"screen": {"width": 1920}}'
```

```json
{"physicalDotsPerInch": 95.624, "physicalDotsPerInchSource": "physical_size", "pxPerCm": 37.647, ...}
```

Give the screen's width in your app's own pixels. Eyetek then finds the
screen of that width, and divides by its physical width. In Python:

```python
import httpx
from eyetek_client import Eyetek

SCREEN_WIDTH = 1920  # the screen's width, in your app's pixels

screen = httpx.post(
    "http://127.0.0.1:8080/api/v1/screen",
    json={"screen": {"width": SCREEN_WIDTH}},
).json()
px_per_cm = screen["pxPerCm"]

with Eyetek() as eyetek:
    for event in eyetek.events(["position"]):
        x_cm, y_cm = event.mixed_pos
        print(round(x_cm * px_per_cm), round(y_cm * px_per_cm))
```

`physicalDotsPerInchSource` says where the density came from:

| Source | Meaning |
|---|---|
| `physical_size` | The operating system's size for the screen of that width |
| `os_physical_dpi` | The operating system's density for the main screen (no screen matched the width) |
| `client` | You sent `physicalDotsPerInch` yourself |
| `assumed` | Eyetek couldn't measure the screen, and assumed 96 pixels per inch |

Eyetek reads screen sizes from the operating system through Qt, which comes
with the `demo` extra (see [Installation](installation.md#the-demo-extra)).
Without it, the density is assumed. Calibration used the same kind of
density, so positions and pixels line up when your app asks the same way.

On a setup with several screens, add the calibrated screen's offset on the
desktop to place positions there.


## Gesture names

Events and the API name gestures in capitals. Left and right are the
user's own, as the recording instructions say ("Close your left eye").

| Event name | In the web app | Group |
|---|---|---|
| `BLINK_LEFT` | Blink left | Eyes and brows |
| `BLINK_RIGHT` | Blink right | Eyes and brows |
| `BLINK_BOTH` | Blink both | Eyes and brows |
| `BROWS_UP` | Brows up | Eyes and brows |
| `BROWS_DOWN` | Brows down | Eyes and brows |
| `PUCKER` | Pucker | Mouth |
| `SMILE` | Smile | Mouth |
| `SMIRK_LEFT` | Smirk left | Mouth |
| `SMIRK_RIGHT` | Smirk right | Mouth |
| `HEAD_TILT_LEFT` | Head tilt left | Head |
| `HEAD_TILT_RIGHT` | Head tilt right | Head |
| `HEAD_TURN_LEFT` | Head turn left | Head |
| `HEAD_TURN_RIGHT` | Head turn right | Head |
| `HEAD_NOD_UP` | Head nod up | Head |
| `HEAD_NOD_DOWN` | Head nod down | Head |
| `SHOULDER_UP_LEFT` | Shoulder up left | Shoulders |
| `SHOULDER_UP_RIGHT` | Shoulder up right | Shoulders |
| `SHOULDER_UP_BOTH` | Shoulder up both | Shoulders |
| `BLINK_EITHER` | Blink either | Combined: `BLINK_LEFT` or `BLINK_RIGHT` |
| `HEAD_TILT_EITHER` | Head tilt either | Combined: `HEAD_TILT_LEFT` or `HEAD_TILT_RIGHT` |

At most one gesture per group is active at a time. A combined gesture
fires when either of its parts does, and has no recording of its own.


## Python client

The `eyetek-client` package is a small client for the HTTP and WebSocket
API. It comes with Eyetek, and installs on its own (`pip install
eyetek-client`) for apps that run elsewhere: it doesn't need PyTorch,
MediaPipe or OpenCV, and works with Python 3.10 or newer.

```python
from eyetek_client import Eyetek

with Eyetek() as eyetek:  # http://127.0.0.1:8080, or $EYETEK_URL
    eyetek.start()  # start tracking with the saved settings
    for event in eyetek.events(["position", "gesture"]):
        if event.type == "position":
            x_cm, y_cm = event.mixed_pos  # from the screen's top-left corner
        elif event.type == "gesture":
            print(event.gesture, event.state)  # e.g. SMILE ACTIVE
```

Events arrive as typed objects (`PositionEvent`, `GestureEvent`, ...). The
client can also control Eyetek:

```python
eyetek.status()  # what's running
eyetek.wait_until_running()  # after start(), until the camera delivers
eyetek.apply({"tracking": {"mode": "head"}, "gestures": {"enabled": True}})
eyetek.stop()

eyetek.settings()  # the saved settings
eyetek.update_settings({"tracking": {"smoothing": 3.0}})
eyetek.cameras()
eyetek.models("tracking")  # calibrations; "gesture" for gesture models
```

`start()` runs tracking as the saved settings describe; while it runs,
calling it again applies changed settings. `apply()` runs a pipeline you
describe instead (options you leave out take their defaults), without
changing the saved settings. Errors raise `EyetekError` subclasses:
`BadRequest`, `Unauthorized`, `NotFound`, and `Busy` (e.g. while a
calibration runs).

The same client for asyncio is `AsyncEyetek`:

```python
import asyncio
from eyetek_client import AsyncEyetek


async def main():
    async with AsyncEyetek() as eyetek:
        async for event in eyetek.events(["gesture"]):
            print(event.gesture, event.state)


asyncio.run(main())
```

An app can also run Eyetek itself, as a child process that stops with it:

```python
from eyetek_client import serve

with serve("--start") as eyetek:  # runs `eyetek serve --start`
    for event in eyetek.events(["gesture"]):
        ...
```


## Settings and data

Eyetek keeps the user's calibrations, gesture models, recordings and
settings in its [data folder](installation.md#where-eyetek-keeps-your-data),
and its web app is where the user manages them. Apps use them through the
API, and keep only their own choices.

- [Who keeps what](#who-keeps-what)
- [Settings of your own](#settings-of-your-own)
- [Example: a setup per user](#example-a-setup-per-user)

### Who keeps what

| Data | Kept by | How apps use it |
|---|---|---|
| Calibrations and gesture models | Eyetek | By ID (`ModelInfo.id`), through the API |
| Recordings | Eyetek | By the path or ID the API returns |
| Settings (`settings.json`) | Eyetek, changed in its web app | Read with `settings()`; run with them, or with [overrides](#settings-of-your-own) |
| Which model, mode or gestures your app wants, per user or otherwise | Your app | Passed as overrides when it starts tracking |

A few rules follow from that:

- **Refer to models by ID; don't read or copy their files.** A model
  belongs to a camera by its [camera UID](glossary.md), which depends on
  the Eyetek installation, and Eyetek lists, labels and deletes models in
  its own folders only. A copy elsewhere is invisible to Eyetek and its
  web app, and goes out of date as soon as the user calibrates again.
- **Store only what you mean to change.** Whatever your app doesn't
  override follows the user's saved settings, so a new calibration or a
  setting changed in the web app reaches your app too.
- **Make models where Eyetek keeps them.** Your app can calibrate with
  its own screens ([custom calibration screens](#custom-calibration-screens)):
  the new model lands in Eyetek's data folder, and with `"activate":
  false` it doesn't replace the user's active model, so your app can keep
  its ID as its own choice. A `label` names it in the web app.
- **Expect models to go away.** The user can delete a model in the web
  app. If an override names a model that no longer exists, Eyetek uses the
  camera's active model instead (and logs it); `pipeline.model_id` and
  `pipeline.gesture_model_ids` in the status say what actually runs.
- **Copy data only on purpose,** for example to export a setup for
  another computer. To move everything, copy the whole data folder,
  including `.instance-id`; otherwise cameras get new UIDs, and models no
  longer find their camera.

### Settings of your own

An app with settings of its own, such as a choice of mode or calibration
per user, can run tracking with them without changing the user's saved
settings. `start()` takes overrides: a partial settings object, in the
same shape as `update_settings()` takes, that applies for this run only.
Whatever it leaves out follows the saved settings, so changes made in
Eyetek's web app still apply.

```python
eyetek.start(
    overrides={
        "tracking": {
            "mode": "head",
            "calibrations": {camera_uid: "model_1790000000_0123.pt"},
        },
        "gestures": {"enabled": True, "gestures": ["SMILE", "BLINK_LEFT"]},
    },
    client="Keyboard (Alex)",  # shown in the status and the web app
)
```

- Overrides may change the `tracking` and `gestures` settings. In the
  `calibrations` and `models` maps, `None` drops the saved choice for a
  camera, so that it uses its newest model.
- They last while tracking runs. Calling `start()` again without them
  keeps them (the web app does that when the user changes a setting);
  `start(overrides=None, client=None)` goes back to the saved settings.
  `stop()` and `apply()` clear them, and a calibration session restores
  them afterwards.
- The status's `pipeline.overrides` and `pipeline.client` say what runs.
  The web app shows a notice naming the client, marks the settings it
  overrides, and offers the user to switch back to their own.

### Example: a setup per user

An app that serves several users keeps each one's choices in its own
storage, in the shape overrides take, and starts tracking with them:

```python
import json
from pathlib import Path

from eyetek_client import Eyetek

SETUPS = Path("setups.json")  # your app's file, not Eyetek's

with Eyetek() as eyetek:
    setups = json.loads(SETUPS.read_text()) if SETUPS.exists() else {}

    # Setting up Alex: head only, with the newest calibration of this
    # camera. Everything else follows Eyetek's saved settings.
    camera = eyetek.cameras()[0]
    tracking = {"mode": "head"}
    calibrations = eyetek.models("tracking", camera.camera_uid)  # oldest first
    if calibrations:
        tracking["calibrations"] = {camera.camera_uid: calibrations[-1].id}
    setups["alex"] = {"tracking": tracking}
    SETUPS.write_text(json.dumps(setups, indent=2))

    # Later: track for Alex
    eyetek.start(overrides=setups["alex"], client="Keyboard (Alex)")
    pipeline = eyetek.wait_until_running()
    print("Calibration in use:", pipeline.model_id)
```

When Alex is done, `eyetek.stop()` stops tracking, or
`eyetek.start(overrides=None, client=None)` hands it back to the saved
settings.


## Python client reference

`Eyetek(url=None, token=None, timeout=30)` connects to `url` (default:
`$EYETEK_URL`, else `http://127.0.0.1:8080`), with an access token for
servers started with `--public` (default: `$EYETEK_TOKEN`). Use it as a
context manager, or call `close()`. Return types are models from
`eyetek_client.models`.

| Method | Returns | Does |
|---|---|---|
| `health()` | `Health` | Checks that the server answers |
| `is_running()` | `bool` | Whether a server answers at the URL, without raising |
| `info()` | `Info` | Versions, platform and model device |
| `status()` | `EngineStatus` | The current state: tracking, recording, session, jobs |
| `meta()` | `Meta` | Gestures, tracking modes and calibration options |
| `cameras()` | `list[CameraModel]` | Connected cameras |
| `pipeline()` | `PipelineStatus` | What tracking runs |
| `start(overrides=..., client=...)` | `EngineStatus` | Starts tracking with the saved settings, or applies changed ones; optionally with [settings of your own](#settings-of-your-own) for this run |
| `apply(config)` | `EngineStatus` | Runs the pipeline `config` describes (a dict or `PipelineConfig`) |
| `stop()` | `EngineStatus` | Stops tracking |
| `wait_until_running(timeout=60, interval=0.25)` | `PipelineStatus` | Waits until the camera delivers frames; raises on error or timeout |
| `settings()` | `Settings` | The saved settings |
| `update_settings(patch)` | `Settings` | Merges a partial settings dict |
| `models(kind, camera_uid=None)` | `list[ModelInfo]` | Calibrations (`"tracking"`) or gesture models (`"gesture"`) |
| `model(kind, model_id)` | `ModelInfo` | One model |
| `active_model(kind, camera_uid)` | `ModelInfo` or `None` | The model a camera uses |
| `label_model(kind, model_id, label)` | `ModelInfo` | Renames a model (`None` removes the label) |
| `delete_model(kind, model_id)` | `None` | Deletes a model |
| `camera_gestures(camera_uid)` | `CameraGestures` | A camera's gesture model and recordings, and which still need training |
| `train_gestures(camera_uid, activate=True, label=None)` | `JobInfo` | Trains a camera's gesture model on its newest recordings; with `activate=False`, the active model stays as it is |
| `jobs()`, `job(job_id)` | `list[JobInfo]`, `JobInfo` | Training jobs |
| `cancel_job(job_id)` | `JobInfo` | Cancels a training job |
| `recording()` | `RecordingInfo` or `None` | The recording in progress |
| `start_recording(kind="record", extra=None, plugins=None)` | `RecordingInfo` | Starts recording, with optional `extra` data saved alongside, and recorder `plugins` (import paths) |
| `stop_recording()` | `RecordingInfo` or `None` | Stops recording |
| `events(types=("position", "gesture", "status", "job"))` | iterator of events | Streams events until the loop breaks |
| `ingest()` | `Ingest` | A connection for sending data (below) |

`Ingest`, used as a context manager, has `send_target(origin, coord,
vel=(0, 0), timestamp=None)` and `send_stream(name, values,
timestamp=None)`.

`AsyncEyetek` has the same methods as coroutines, `events()` as an async
iterator, and `aclose()` in place of `close()`. Its `ingest()` returns an
`AsyncIngest`.

`serve(*args, port=8080, token=None, python=None, env=None, timeout=60)`
runs `eyetek serve` with `args` in a child process, using the `python`
interpreter (default: the current one) and extra `env` variables. It
waits up to `timeout` seconds for the server, yields an `Eyetek` client
for it, and stops it on exit.

Errors raise `EyetekError`, with the server's message (`detail`) and
HTTP status (`status_code`). Its subclasses are `BadRequest` (400, 422),
`Unauthorized` (401, 403), `NotFound` (404) and `Busy` (409).


## WebSocket

`ws://127.0.0.1:8080/api/v1/events?types=position,gesture` streams events
as JSON text messages. `types` is a comma-separated list of the event types
above; without it, the stream sends `position`, `gesture`, `status` and
`job`. When `status` is among the types, the current status comes first.

`ws://127.0.0.1:8080/api/v1/ingest` takes messages from apps:

```json
{"type": "target", "origin": [0, 0], "coord": [640, 360]}
{"type": "stream", "name": "heart_rate", "values": [72.0]}
```

- **`target`**: an on-screen target, in pixels (`origin` is the drawing
  area's offset on the screen), e.g. to record where the user was asked to
  look.
- **`stream`**: a sample of any external data stream, recorded alongside the
  camera data.

`timestamp` (ms) is optional in both; it defaults to when the message
arrives. Invalid messages are answered with `{"type": "error", "detail":
...}`. In Python, `eyetek.ingest()` sends these.

Any WebSocket library can connect, except from a web page (see [Browser
apps](#browser-apps)). For example, in Node 22 or newer, which has
WebSocket built in:

```js
const ws = new WebSocket("ws://127.0.0.1:8080/api/v1/events?types=gesture")
ws.onmessage = (message) => {
  const event = JSON.parse(message.data)
  console.log(event.gesture, event.state)
}
```


## ZeroMQ

Eyetek also publishes its events on a ZeroMQ PUB socket, at
`tcp://127.0.0.1:15578`. Each message has two frames: the event type (e.g.
`b"position"`), and the JSON event. Subscribe by type:

```python
import json
import zmq

socket = zmq.Context().socket(zmq.SUB)
socket.connect("tcp://127.0.0.1:15578")
socket.setsockopt(zmq.SUBSCRIBE, b"gesture")
while True:
    kind, data = socket.recv_multipart()
    print(json.loads(data))
```

The `EYETEK_PORT_BASE` environment variable moves all of Eyetek's ZeroMQ
ports together (see [Command line](cli.md#environment-variables)). Eyetek's
other ZeroMQ ports carry its internal messages, whose format may change at
any time; use this one.


## Live video

`ws://127.0.0.1:8080/api/v1/video?camera=<camera UID>&landmarks=face,pose`
streams a camera's video while tracking runs, as the web app's Monitor page
shows it. Only the tracking pipeline's cameras stream: the tracking camera,
the gesture camera, and [extra cameras](glossary.md) (`extra_cameras` in
the settings).

Each binary message is one frame:

1. 4 bytes: the length of the JSON header, big-endian.
2. The JSON header: `camera`, `timestamp`, `width`, `height`, and for each
   requested kind of landmarks (`face`, `pose`), a list of `[x, y]` points
   normalized to the frame (0 to 1), or `null` when none were found.
3. The frame, as JPEG.

`landmarks` is optional, and `fps` limits the frame rate (default 15, at
most 30). When frames come faster than a client reads them, older ones are
skipped. [`api/video.py`](https://github.com/humatic/eyetek/blob/main/packages/eyetek/src/eyetek/api/video.py) has
the details.


## HTTP API

The HTTP API, under `/api/v1`, controls everything the web app does. A
running Eyetek serves interactive documentation at
<http://127.0.0.1:8080/docs> (the page loads its scripts from a CDN, so it
needs internet access), and its OpenAPI schema is committed as
[`api/openapi.json`](https://github.com/humatic/eyetek/blob/main/api/openapi.json) (`eyetek openapi` prints it).

| Endpoints | Purpose |
|---|---|
| `GET /health`, `/info`, `/status`, `/meta` | Liveness; version and machine; current state; gestures, tracking modes and calibration options |
| `GET /cameras` | Connected cameras |
| `GET`, `PUT /pipeline`; `POST /pipeline/start`, `/pipeline/stop` | What tracking runs; start it with the saved settings (and optional overrides), or stop it |
| `GET`, `PATCH /settings` | The saved settings (a partial object merges into them) |
| `GET /models/{kind}`, `/models/{kind}/active/{camera_uid}`; `PATCH`, `DELETE /models/{kind}/{id}` | Tracking calibrations and gesture models |
| `GET /gestures/{camera_uid}`; `POST /gestures/{camera_uid}/train` | A camera's gesture recordings and model; train it |
| `GET /jobs`; `GET`, `DELETE /jobs/{id}` | Training jobs; cancel one |
| `GET`, `POST /recording`; `POST /recording/stop` | Recording |
| `POST /screen` | The screen's pixel density |

For example, to start tracking with gestures on, from the shell:

```bash
curl -X PUT http://127.0.0.1:8080/api/v1/pipeline \
     -H "Content-Type: application/json" \
     -d '{"gestures": {"enabled": true}}'
```

The API's version is part of its path (`/api/v1`), and `GET /api/v1/info`
reports it.


## Recording data

Eyetek can record everything it sees, time-aligned, for research or for
training models of your own. The web app's [Monitor](user-guide.md#monitor)
page records too. From Python:

```python
# While tracking runs
info = eyetek.start_recording(extra={"participant": "P01"})
...
eyetek.stop_recording()
print(info.path)
```

Recordings go to the data folder's `record/` folder (see
[Installation](installation.md#where-eyetek-keeps-your-data)), one folder
each:

| File | Contents |
|---|---|
| `record.json` | When it started, which cameras, your `extra` data, and what was known about the screen's size and the cameras' fields of view (`system`; `null` where not set) |
| `camera_<id>.mp4` | Each camera's video |
| `camera_<id>.npz` | Each camera's frame times, face and pose landmarks, and raw position estimates |
| `filtered_positions.npz` | The position events |
| `targets.npz` | Targets sent to `/ingest` |
| `stream_<name>.npz` | Samples of each external stream sent to `/ingest` |

Every streaming camera is recorded, including [extra
cameras](glossary.md). Recorder plugins (`plugins=[...]`, import paths of
`eyetek.plugin.BasePlugin` subclasses) can add data of their own.

`.npz` files are NumPy archives (`numpy.load`). External streams, such as
data from other sensors, are a way to line them up with the video and
tracking data.


## Custom calibration screens

The web app calibrates over two WebSocket sessions, which other apps can
drive with screens of their own: `/api/v1/sessions/tracking-calibration`
and `/api/v1/sessions/gesture-calibration`. The client draws the targets
and streams their positions; the server records, trains, and activates the
new model. The `start` message can ask for the new model to be left
inactive (`"activate": false`), for an app that keeps its own choice of
model, and give it a `label`. Their message protocols are documented in
[`api/sessions.py`](https://github.com/humatic/eyetek/blob/main/packages/eyetek/src/eyetek/api/sessions.py), and
the web app's [`sessions.ts`](https://github.com/humatic/eyetek/blob/main/webui/src/api/sessions.ts) is a complete
client.

While a session runs, Eyetek is reserved for it: other changes are refused
with HTTP 409 until it ends.


## Security and remote access

Eyetek controls a camera and emits events that can drive a computer, so by
default it only answers on this computer:

- The HTTP API and web app listen on `127.0.0.1`, and refuse requests that
  address them by another name (which blocks DNS rebinding attacks).
- Requests from web pages on other sites are refused: browsers send their
  origin, and only the web app's own is accepted.
- The ZeroMQ ports listen on `127.0.0.1` only.

To use Eyetek from another machine, start it with `--public`:

```bash
eyetek serve --public            # generates an access token
eyetek serve --public --token mysecret
```

It then listens on all network interfaces, and every API request needs the
token, in one of these ways:

- An `Authorization: Bearer <token>` header.
- A `?token=` query parameter.
- A cookie, for browsers. Opening the address that `eyetek serve` prints
  at startup (which ends in `?token=...`) sets it.

`eyetek-client` takes the token as `Eyetek(url, token=...)`, or from
`$EYETEK_TOKEN`.

> **The token doesn't cover ZeroMQ.** With `--public`, Eyetek's ZeroMQ ports
> are open to the network without authentication too. Use `--public` on
> trusted networks only.
