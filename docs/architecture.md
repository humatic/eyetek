# Architecture

How Eyetek works inside: the processes it runs, how a video frame becomes
a position or a gesture, and where each part lives in the code. Read this
before working on Eyetek; [Development](development.md) covers the
workflow.

Module paths below are relative to the `eyetek` package,
[`packages/eyetek/src/eyetek/`](https://github.com/humatic/eyetek/tree/main/packages/eyetek/src/eyetek).

- [The big picture](#the-big-picture)
- [Processes](#processes)
- [The event bus](#the-event-bus)
- [Tracking: from frame to position](#tracking-from-frame-to-position)
- [Gestures](#gestures)
- [The engine](#the-engine)
- [The HTTP API and the web app](#the-http-api-and-the-web-app)
- [Module map](#module-map)
- [Where to start reading](#where-to-start-reading)


## The big picture

```mermaid
flowchart LR
    cam([Webcam]) --> camera["Camera worker<br/>(OpenCV)"]
    camera -- frames --> landmarker["Landmarker<br/>(MediaPipe face + pose)"]
    landmarker -- landmarks --> inference["Inference<br/>(gaze model, gesture models)"]
    inference -- "estimates per camera" --> filter["Filter<br/>(fuse, mix, smooth;<br/>gestures on/off)"]
    filter -- "positions, gestures" --> bus{{Event bus}}
    bus --> api["HTTP API<br/>(REST, WebSocket)"]
    bus --> relay["JSON relay<br/>(ZeroMQ)"]
    bus --> recorder[Recorder]
    api --> webapp([Web app])
    api --> apps([Apps])
    relay --> apps
```

A webcam's frames go through a chain of workers, each in its own process:
the **camera worker** captures them, the **landmarker** finds the face and
body in them with [MediaPipe](https://ai.google.dev/edge/mediapipe), and
**inference** runs Eyetek's PyTorch models on the landmarks, estimating
where the eyes and head point on the screen and how likely each gesture
is. The **filter** turns those per-frame estimates into the final position
and into gesture start and stop events.

The workers talk over an **event bus** built on
[ZeroMQ](https://zeromq.org/). Everything else listens to it too: the
**HTTP API** (and through it the web app and Python apps), a **JSON
relay** for native apps, and the **recorder**. The **engine** runs it all:
it starts and supervises the workers, records, trains models, and keeps
settings.


## Processes

`eyetek serve` runs one main process, and starts others as needed:

| Process | Runs | Lives |
|---|---|---|
| Main | The engine, the event bus, the JSON relay, the web server (uvicorn), the pipeline supervisor, and optional video broadcasting, as threads | While Eyetek runs |
| Camera worker | Capture from one camera (one process per camera) | While tracking runs |
| Landmarker | MediaPipe's face and pose landmarkers, one pair per camera | While tracking runs |
| Inference | The gaze model and gesture models, plus the filter (as a thread) | While tracking runs |
| Recorder | Writing a recording to disk | While recording |
| Job | One training job (a calibration, or a gesture model) | Until the job ends |

The set of processes for tracking is one `ServerInstance` (`server.py`):
the engine starts a new one whenever what should run changes, and stops
it when tracking stops. Processes use multiprocessing's `spawn` start
method on every platform (`common/context.py`), so a worker's arguments
must be picklable, and it imports its modules afresh.


## The event bus

The bus is a ZeroMQ proxy (`event_proxy.py`): publishers connect to its
sink (an XSUB socket), subscribers to its output (an XPUB socket), so no
worker needs to know about any other. The engine owns it for its whole
life, so it survives pipeline restarts.

- **Messages** are a one-byte type and a packed binary payload
  (`messages.py`, with the types in `event_proxy.py`). They're internal,
  and may change at any time.
- **Large data doesn't go over the bus.** Camera frames and landmark
  results are written into shared-memory ring buffers
  (`common/shared_mem.py`); the bus only carries small headers saying which
  buffer and slot to read.
- **Public events** are the JSON versions of the messages that apps may
  use (`events.py`), whose schema is part of the HTTP API. The WebSocket
  event stream and the JSON relay (`relay.py`) both send them.

| Port | Use | Listens on |
|---|---|---|
| 15574 | Held by the running Eyetek, so that only one runs per machine | `127.0.0.1` |
| 15575 | Bus sink: publishers connect here | `127.0.0.1` |
| 15576 | Bus output: subscribers connect here | `127.0.0.1` |
| 15577 | Video broadcast (compressed frames for other programs; off by default) | `127.0.0.1` |
| 15578 | JSON relay: the public events, for apps | `127.0.0.1`, or every interface with `--public` |
| 8080 | HTTP: the API and the web app | `127.0.0.1`, or every interface with `--public` |

`EYETEK_PORT_BASE` moves the ZeroMQ ports together (`addresses.py`).
The bus and the video broadcast stay on `127.0.0.1` even with `--public`:
they have no authentication, and whatever reaches the sink can publish
events, such as gestures and positions. HTTP requests need the access
token with `--public`, and the JSON relay only sends.


## Tracking: from frame to position

1. **Capture** (`camera.py`): the camera worker reads frames with OpenCV,
   asking for 640×480 MJPG, and timestamps each at capture. Each camera
   has a UID, a hash of its name, backend, USB IDs and where it's
   attached, and of the installation's ID (stored in the data folder as
   `.instance-id`). On Linux that's read from sysfs: its USB port, else
   its place in sysfs, so that the UID doesn't follow the order cameras
   appear in. Elsewhere it's the device path, which already identifies
   the camera (on Windows its serial number, else its port; on macOS its
   USB location).
   Calibrations and gesture models refer to their camera by it.
2. **Landmarks** (`landmarker.py`, `mediapipe.py`): MediaPipe's Face
   Landmarker finds the face's landmarks, blendshapes (e.g. how far each eye
   looks up), and the head's transformation matrix. Its Pose Landmarker
   finds the shoulders and body, for shoulder gestures. Both models ship
   with Eyetek (`assets/mediapipe/`).
3. **Gaze** (`inference.py`, `model/`): the gaze model, in PyTorch, takes
   the face landmarks, the eye blendshapes and the head's matrix, plus the
   camera's intrinsics (its field of view and position relative to the
   screen). It estimates the eyes' and head's positions and orientations,
   and where the left eye, the right eye and the head point on the screen,
   in centimeters from its top-left corner. It runs batched, on the GPU
   when there is one (`device.py`).
4. **Filter** (`inference.py`, `FilterWorker`): for each of the three
   estimates, combines the cameras (weighting precise and recent
   estimates more; with several cameras, also each camera's calibration
   error where they're looking, from its error map, `error_maps.py`),
   then mixes the three, weighted by how precise each is
   and by the tracking mode's weights (`tracking.py`). An adaptive filter smooths the result,
   with the Steadiness setting as its threshold. The result is the
   `position` event.
5. **Body joystick** (`body.py`): in the Body tracking mode, the gaze
   model doesn't run. Instead, each frame gives how far the user leans
   right and forward: by default from the face landmarker's head pose, as
   where the head pivots on the neck (a point fitted to recordings of head
   turns, nods and tilts, which hardly move it); or from pose landmarks,
   as how far left or right they are and how big they look, which grows
   when leaning towards the camera. The filter subtracts the
   resting posture (a running median, so a lean held long enough
   becomes the new rest), smooths the lean with a One Euro filter,
   and turns it into a velocity beyond a dead zone. The result is the
   `joystick` event; apps move the cursor with it.
6. **Body assist** (`assist.py`): in the other modes, the joystick offsets
   the positions, like a joystick that sets a position rather than a
   speed, up to a limit. At rest there's no offset, so the positions are
   as without it.

The generic model (`assets/base.pt`) works with any camera. A calibration
is a copy of it fine-tuned for one camera and seat (`model/finetuner.py`).
During calibration the user looks at targets whose screen positions are
known; Eyetek measures how steadily they look at each (`dwell.py`), and
moves on once they have. The steady moments become the training data.


## Gestures

- **Model** (`gestures/model.py`): each camera has one gesture model, made
  of independent groups of mutually exclusive gestures, such as the mouth
  gestures (`gestures/types.py`). Each group reads either the face or the
  pose landmarks, and gives each of its gestures a probability, so that at
  most one per group is likely at a time.
- **Live** (`gestures/processor.py`): the inference worker runs the models
  on every frame, publishing `raw_gesture` probabilities. The filter turns
  them into `gesture` events: a gesture becomes active once its (smoothed)
  probability stays high for a short moment, and inactive when it drops
  again.
- **Training** (`gestures/train.py`): a gesture recording follows a target
  sweeping out and back, so its timing says when the gesture should be
  active. A recording labels its own gesture, and is a negative example for
  the other gestures of its group. Training uses the newest recording of
  each gesture, and runs as a job.


## The engine

The engine (`engine.py`) is the long-lived core of the server:

- **Pipeline**: runs one pipeline at a time, described by a
  `PipelineConfig` (`config.py`). `pipeline.py` resolves a config into
  concrete cameras, model files and worker arguments, filling defaults
  from the settings, such as each camera's active calibration. An app can
  start the pipeline with settings overrides for one run
  (`settings.py`'s `apply_overrides`); the engine keeps them, and resolves
  with them, until the pipeline stops or is replaced.
- **Supervision**: watches the workers, restarts the pipeline when one
  dies (unless it keeps dying), and reports a camera that
  doesn't start.
- **Sessions**: a calibration claims the engine, so that other changes
  are refused until it ends (`EngineBusy`, HTTP 409). The previous
  pipeline is restored afterwards.
- **Recording** (`recorder.py`): a recorder process subscribes to the bus,
  and writes video, landmarks, positions and other data to a folder.
- **Jobs** (`jobs.py`): training runs in subprocesses, reporting progress
  back; the engine then registers the new model and makes it active.
- **Models and settings**: `registry.py` lists calibrations and gesture
  models (a model's ID is its file name; metadata lives next to it in a
  JSON file), and `settings.py` keeps the settings: the machine's in
  `settings.json`, and the active profile's tracking, gesture and mouse
  settings (the Default profile's also in `settings.json`, the others' in
  `profiles/`). `SettingsStore` merges the two for every read, and splits
  every write between them, so the rest of the engine sees one
  `Settings`.
- **Status**: changes to the pipeline, recordings, sessions and jobs are
  published on the bus as engine events, which the API forwards as
  `status` and `job` events. The settings travel the same way, as
  `settings` events, whenever the saved settings in use change or another
  profile becomes active: the store's `on_change` tells the engine, which
  publishes them.


## The HTTP API and the web app

- **API** (`api/`): `api/app.py` builds a [FastAPI](https://fastapi.tiangolo.com/)
  app with the REST endpoints (`api/routes.py`), the WebSocket event
  stream and ingest (`api/ws.py`), the calibration sessions
  (`api/sessions.py`), live video with landmarks for the Monitor page
  (`api/video.py`, which reads frames and landmarks from shared memory),
  and the security checks (`api/security.py`). uvicorn
  serves it from a thread of the main process (`api/uvicorn.py`).
- **Web app**: a React app ([`webui/`](https://github.com/humatic/eyetek/tree/main/webui))
  that only uses the API. Eyetek serves its built files from
  `eyetek/webui/`, falling back to its page for unknown paths so that it
  can handle its own routes.
- **Clients**: the API's OpenAPI schema is the contract. The Python
  client's models and the web app's types are generated from it (see
  [Repository and builds](repository.md#generated-code)).
- **Eyetek Mouse** ([`packages/eyetek-mouse/`](https://github.com/humatic/eyetek/tree/main/packages/eyetek-mouse)):
  a desktop app on the public API, through the Python client: `status`,
  `settings`, `position`, `joystick` and `gesture` events in, the
  operating system's mouse pointer out. Nothing in the server is specific
  to it except its settings section, `mouse` (and the web app's Mouse
  page, which edits it).

`server.py`'s `ServerManager` is a legacy control layer kept for the Qt
demo app (`eyetek-demo`) until it moves to the engine and the API. New code
should use the engine.


## Module map

| Module | Responsibility |
|---|---|
| `cli.py`, `doctor.py` | The `eyetek` command, and `eyetek doctor` |
| `engine.py` | The engine: pipeline, supervision, sessions, recording, jobs |
| `config.py`, `pipeline.py`, `tracking.py` | What runs: the pipeline config, its resolution, tracking modes |
| `server.py` | `ServerInstance`: the worker processes of one pipeline |
| `camera.py`, `uid_migration.py` | Finding cameras, their UIDs, and the camera worker |
| `camera_specs.py`, `fov.py`, `screen.py` | What's known about the cameras and the screen, and measuring a camera's angles of view |
| `landmarker.py`, `mediapipe.py` | The landmarker worker, and MediaPipe glue |
| `inference.py`, `error_maps.py` | The inference worker and the filter |
| `body.py`, `assist.py` | The body joystick, and Body assist |
| `model/` | The gaze model, camera intrinsics, calibration fine-tuning and training |
| `dwell.py` | Detecting when the user looks steadily at a target |
| `gestures/` | Gesture types, models, live processing, training, evaluation |
| `event_proxy.py`, `messages.py` | The bus and its binary messages |
| `events.py`, `relay.py` | Public JSON events, and their ZeroMQ relay |
| `recorder.py`, `video_writer.py`, `video_broadcast.py`, `data_loader.py`, `plugin.py` | Recording, broadcasting video, and reading recordings back |
| `registry.py`, `settings.py`, `jobs.py` | Models, settings, background jobs |
| `mouse.py` | Eyetek Mouse's actions and settings, as the server knows them |
| `api/` | The HTTP API and the web app's serving |
| `common/` | Multiprocessing, ZeroMQ, shared memory, logging, app directories |
| `addresses.py`, `device.py` | Ports, and the PyTorch device |
| `assets/` | Bundled models: the generic gaze model and MediaPipe's |


## Where to start reading

1. `engine.py`: its docstring, then `apply()` and `_supervise()`.
2. `pipeline.py`: how a config becomes a running pipeline.
3. `server.py`, `ServerInstance.start()`: the workers it starts.
4. `inference.py`, `InferenceWorker.run()` and `FilterWorker`: where
   landmarks become positions and gestures.
5. `api/routes.py` and `api/ws.py`: the API, the same way apps see it.
