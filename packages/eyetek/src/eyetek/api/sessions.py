"""
Guided calibration sessions over WebSocket, driven by a client UI that draws
the targets (the web app, or another app's own screens):

- tracking calibration: the user fixates a series of targets; dwell on each
  is measured from the base model's gaze, and the recording is fine-tuned
  into a calibrated model for the camera; with several cameras, each is
  calibrated in turn (alone, with a recording of its own), and trained on
  its own recording
- gesture calibration: the user performs a gesture in time with a target
  sweeping out and back; the recording retrains the camera's gesture model,
  or is kept for training later (with other gestures recorded meanwhile)
- camera measurement: the user holds a chessboard up to a camera, whose
  angles of view are fitted from it (nothing is recorded)
- target recording: the user follows a sequence of targets that hold still
  then move on, timed rather than measured, on every connected camera at
  once; the recording is kept as training data for the base gaze model
  (`eyetek train-tracking`), and nothing is trained

During a session the engine is claimed (others get 409), runs a dedicated
pipeline, and (calibrations) records. Afterwards the previous pipeline is
restored, and a new model becomes the camera's active one (unless the
client asks otherwise). Cancelling, disconnecting, or an error discards the
recording.
"""

import asyncio
import contextlib
import logging
import time

import zmq

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..addresses import get_event_pub_addr, get_event_sink_addr
from ..camera import find_camera
from ..config import GestureConfig, PipelineConfig, TrackingConfig
from ..dwell import DwellAccumulator
from ..engine import EngineError
from ..event_proxy import (
    CAMERA_FRAME_EVENT,
    POSITION_EVENT,
    pack_event,
    unpack_event_message,
)
from ..fov import FovMeasurement
from ..gestures import CALIBRATION_DIRECTIONS, COMBINED_GESTURES, Gesture
from ..inference import CALIBRATION_WEIGHTS
from ..messages import TargetEvent
from ..screen import describe_screen
from .schemas import (
    GESTURE_CALIBRATION_DEFAULTS,
    GESTURE_CALIBRATION_LIMITS,
    TARGET_RECORDING_DEFAULTS,
    TARGET_RECORDING_LIMITS,
    TRACKING_CALIBRATION_DEFAULTS,
    TRACKING_CALIBRATION_LIMITS,
    get_dwell_preset,
)
from .video import VideoStream
from .ws import bus_socket


logger = logging.getLogger(__name__)


router = APIRouter()


# Gaze is ignored this long after a new target appears, while the eyes move
# to it (as the Qt demo's DwellCalibrationApp)
RESET_TIME = 0.5

# No gaze for this long: the camera has lost the face
TRACKING_TIMEOUT = 1.0

# Calibration pipeline: the base model, eyes only (dwell is measured on eye
# position), no smoothing, no gestures
CALIBRATION_PIPELINE = dict(
    tracking=TrackingConfig(
        model="base", weights=CALIBRATION_WEIGHTS, smoothing=0
    ),
    gestures=GestureConfig(enabled=False),
)


# Camera measurement pipeline: the camera alone
FOV_PIPELINE = dict(
    tracking=TrackingConfig(enabled=False),
    gestures=GestureConfig(enabled=False),
    face=False,
    pose=False,
)

# Seconds between the frames looked at for the chessboard (a view counts
# once the board is found in two in a row, in the same place)
FOV_INTERVAL = 0.15


class InvalidInput(ValueError):
    pass


class SessionCancelled(Exception):
    """The client cancelled or went away."""


def _number(settings, key, limits, default=None):
    value = settings.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidInput(f'"{key}" must be a number')
    low, high = limits
    if not low <= value <= high:
        raise InvalidInput(f'"{key}" must be between {low} and {high}')
    return value


def _model_options(start):
    """The start message's options for the new model: activate, label."""
    activate = start.get("activate", True)
    if not isinstance(activate, bool):
        raise InvalidInput('"activate" must be true or false')
    label = start.get("label")
    if label is not None and not isinstance(label, str):
        raise InvalidInput('"label" must be a string')
    return dict(activate=activate, label=label or None)


def _whole(settings, key, limits, default=None):
    value = settings.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidInput(f'"{key}" must be a whole number')
    return _number(settings, key, limits, default)


class Session:
    """
    Shared machinery: claim the engine, run the calibration pipeline and
    record; then train, and clean up whatever happens.
    """

    def __init__(self, websocket, engine, owner):
        self.websocket = websocket
        self.engine = engine
        self.owner = owner
        self.claim = None
        self.recordings = []  # this session's, newest last
        self.job = None
        self.saved = False
        self.incoming = asyncio.Queue()
        self._receiver = None

    async def send(self, **message):
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await self.websocket.send_json(message)

    async def _receive(self):
        try:
            while True:
                await self.incoming.put(await self.websocket.receive_json())
        except (WebSocketDisconnect, RuntimeError, ValueError):
            await self.incoming.put(None)  # gone

    def start_receiving(self):
        self._receiver = asyncio.ensure_future(self._receive())

    async def messages(self, timeout):
        """Client messages received within `timeout` (None: went away)."""
        try:
            messages = [
                await asyncio.wait_for(self.incoming.get(), timeout=timeout)
            ]
        except asyncio.TimeoutError:
            return []
        while not self.incoming.empty():
            messages.append(self.incoming.get_nowait())
        return messages

    def find_camera(self, spec):
        """A camera by spec; default the first tracking camera."""
        if spec is None:
            cameras = self.engine.effective_settings().tracking.cameras
            spec = cameras[0] if cameras else None
        cameras = self.engine.list_cameras()
        if spec is None:
            if not cameras:
                raise InvalidInput("No cameras connected")
            return cameras[0]
        try:
            return find_camera(spec, cameras=cameras)
        except ValueError:
            raise InvalidInput(f"Camera not connected: {spec}")

    def find_cameras(self, specs):
        """
        Cameras by spec (a list, without repeats); default the tracking
        cameras from the settings, else the first camera.
        """
        if specs is None:
            specs = self.engine.effective_settings().tracking.cameras
        if not specs:
            return [self.find_camera(None)]
        if not isinstance(specs, list):
            raise InvalidInput('"cameras" must be a list of cameras')
        cameras = []
        for spec in specs:
            camera = self.find_camera(spec)
            if camera not in cameras:
                cameras.append(camera)
        return cameras

    async def claim_engine(self):
        """Claim the engine, unless already; EngineBusy if another has."""
        if self.claim is None:
            self.claim = await asyncio.to_thread(self.engine.claim, self.owner)

    async def run_pipeline(self, cameras, config):
        """
        Claim the engine (unless already), and run a pipeline tracking with
        the cameras.
        """
        engine = self.engine
        await self.claim_engine()
        config = PipelineConfig(**config)
        config.tracking = config.tracking.model_copy(
            update=dict(cameras=[c.camera_uid for c in cameras])
        )
        await asyncio.to_thread(engine.apply, config, self.claim)

    @property
    def recording(self):
        """The newest recording, if any."""
        return self.recordings[-1] if self.recordings else None

    async def begin(self, cameras, kind, extra):
        """Run the calibration pipeline, and start recording."""
        await self.run_pipeline(cameras, CALIBRATION_PIPELINE)
        recording = await asyncio.to_thread(
            self.engine.start_recording, kind, extra, None, self.claim
        )
        self.recordings.append(recording)

    def state(self):
        """acquiring, ready, or error (with the engine's message)."""
        status = self.engine.status()
        pipeline = status.pipeline
        if pipeline.state == "error":
            return "error", pipeline.error
        recording = status.recording
        if pipeline.state == "running" and recording and recording.ready:
            return "ready", None
        return "acquiring", None

    async def stop_recording(self):
        """Stop recording, keeping the engine; returns the recording."""
        return await asyncio.to_thread(self.engine.stop_recording, self.claim)

    async def finish_recording(self):
        """Stop recording and give the engine back; returns the recording."""
        info = await self.stop_recording()
        await self.release()
        return info

    async def release(self):
        claim, self.claim = self.claim, None
        if claim is not None:
            await asyncio.to_thread(self.engine.release, claim)

    async def wait_for_job(self, job):
        """Report a job's progress; returns its result, or raises."""
        self.job = job
        while True:
            info = await asyncio.to_thread(self.engine.jobs.get, job.id)
            if info.step is not None:
                await self.send(
                    type="training", step=info.step, total=info.total
                )
            if info.state == "succeeded":
                self.job = None
                return info.result
            if info.state in ("failed", "cancelled"):
                self.job = None
                raise EngineError(f"Training {info.state}: {info.error}")
            for msg in await self.messages(timeout=0.25):
                if msg is None or msg.get("type") == "cancel":
                    raise SessionCancelled()

    async def cleanup(self):
        if self._receiver:
            self._receiver.cancel()
        engine = self.engine
        if self.claim is not None:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(engine.stop_recording, self.claim)
        if self.job is not None:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(engine.jobs.cancel, self.job.id)
        if not self.saved:
            for recording in self.recordings:
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(
                        engine.discard_recording, recording
                    )
        # Last: once the engine is free, the session is all cleaned up
        await self.release()
        with contextlib.suppress(Exception):
            await self.websocket.close()


async def _run_session(websocket, session, protocol):
    """Run a protocol coroutine with uniform error handling and cleanup."""
    try:
        await protocol(session)
    except (WebSocketDisconnect, SessionCancelled):
        pass
    except (InvalidInput, EngineError, ValueError) as e:
        logger.warning("%s failed: %s", session.owner.capitalize(), e)
        await session.send(type="error", detail=str(e))
    except Exception as e:
        logger.exception("%s failed", session.owner.capitalize())
        await session.send(type="error", detail=str(e) or type(e).__name__)
    finally:
        # Even if this task is cancelled (e.g. the server stops it as the
        # client goes away mid-switch), the engine is given back, and the
        # recordings discarded
        await asyncio.shield(asyncio.ensure_future(session.cleanup()))


# --- Tracking calibration --------------------------------------------------


def _tracking_settings(start):
    settings = start.get("settings") or {}
    preset = settings.get(
        "dwell_preset", TRACKING_CALIBRATION_DEFAULTS["dwell_preset"]
    )
    try:
        dwell_kwargs = get_dwell_preset(preset)
    except KeyError:
        raise InvalidInput(f"Unknown dwell_preset: {preset}")
    return dict(
        repeat=_whole(
            settings,
            "repeat",
            TRACKING_CALIBRATION_LIMITS["repeat"],
            TRACKING_CALIBRATION_DEFAULTS["repeat"],
        ),
        fullscreen=bool(
            settings.get(
                "fullscreen", TRACKING_CALIBRATION_DEFAULTS["fullscreen"]
            )
        ),
        dwell_preset=preset,
    ), dwell_kwargs


@router.websocket("/sessions/tracking-calibration")
async def tracking_calibration(websocket: WebSocket):
    """
    One tracking calibration of one or more cameras. With several, each is
    calibrated in turn, alone in the pipeline and with a recording of its
    own: the client shows the targets once per camera.

    client: {type: "start", cameras?, settings?, screen?, extra?, activate?,
             label?}
      cameras: those to calibrate, in order (default: the settings'
      tracking cameras, else the first camera); settings: {repeat,
      dwell_preset, fullscreen}; screen is what the client knows about its
      screen and window, e.g. {screen: {width, height}} in its own pixels
      (see describe_screen); extra is saved with the recordings; activate
      (default true) makes each calibration its camera's active one; label
      is saved with them
    For each camera:
      server: {type: "camera", index, total, camera}  this camera's turn
      server: {type: "state", state: "acquiring" | "ready"}
      client: {type: "reset", target}  a new target (index) appears: dwell
        starts over (ignoring gaze for a moment while the eyes move)
      server: {type: "dwell", value, target}  per gaze sample, 0..1
      server: {type: "tracking", tracking}  whether a face is being tracked
      client: {type: "target", timestamp, origin, coord, vel}  every frame
      client: {type: "finish"}  this camera's targets are done
    server: {type: "training", step, total}  over every camera's model
    server: {type: "saved", calibrations}  one per camera, in order, now
      the cameras' active ones (unless activate is false)
    client: {type: "cancel"} (or disconnecting) discards everything
    server: {type: "error", detail}
    """
    await websocket.accept()
    engine = websocket.app.state.engine
    session = Session(websocket, engine, "a tracking calibration")
    await _run_session(websocket, session, _tracking_protocol)


async def _tracking_protocol(session):
    start = await session.websocket.receive_json()
    if start.get("type") != "start":
        raise InvalidInput('Expected a "start" message')
    settings, dwell_kwargs = _tracking_settings(start)
    options = _model_options(start)
    specs = start.get("cameras")
    if specs is None and start.get("camera") is not None:
        specs = [start["camera"]]
    cameras = await asyncio.to_thread(session.find_cameras, specs)
    screen = describe_screen(
        start.get("screen"), session.engine.settings.get().screen
    )
    settings = dict(settings, **dwell_kwargs)
    await session.claim_engine()  # a busy engine fails before any turn

    # Each camera in turn, as if calibrated on its own
    recordings = {}  # camera UID -> recording path
    for index, camera in enumerate(cameras):
        await session.send(
            type="camera",
            index=index,
            total=len(cameras),
            camera=camera._asdict(),
        )
        await session.send(type="state", state="acquiring")
        extra = dict(
            screen=screen,
            settings=settings,
            camera=camera._asdict(),
            client=start.get("extra"),
            source="eyetek-api",
        )
        await session.begin([camera], "calib", extra)
        if index == 0:
            session.start_receiving()
        if not await _dwell_routine(session, dwell_kwargs):
            return  # cancelled: discarded in cleanup
        last = index == len(cameras) - 1
        if last:
            await session.send(type="training", step=0, total=None)
        recording = await session.stop_recording()
        recordings[camera.camera_uid] = recording.path
    await session.release()

    # -- Training ------------------------------------------------------------
    job = await asyncio.to_thread(
        session.engine.finetune,
        recordings,
        dwell_kwargs["dwell_time"],
        settings,
        **options,
    )
    calibrations = (await session.wait_for_job(job))["calibrations"]
    session.saved = True
    logger.info(
        "Saved tracking calibrations %s",
        ", ".join(c["id"] for c in calibrations),
    )
    await session.send(type="saved", calibrations=calibrations)


async def _dwell_routine(session, dwell_kwargs):
    """
    The targets of one camera's calibration: dwell on each, measured on the
    pipeline's position, until the client finishes (True) or cancels or
    goes away (False).
    """
    accumulator = DwellAccumulator(**dwell_kwargs)
    target = -1  # no target shown yet: no dwell
    ignore_until = last_gaze = 0
    tracking = None
    state = "acquiring"

    with (
        bus_socket(zmq.SUB, get_event_pub_addr()) as gaze,
        bus_socket(zmq.PUB, get_event_sink_addr()) as sink,
    ):
        gaze.setsockopt(zmq.SUBSCRIBE, POSITION_EVENT)
        while True:
            new_state, error = session.state()
            if new_state == "error":
                raise EngineError(error)
            if new_state != state:
                state = new_state
                await session.send(type="state", state=state)

            # Gaze from the base model (FilteredPosition, cm)
            value = None
            while await gaze.poll(0):
                msg_type, msg = (await gaze.recv_multipart())[:2]
                pos = unpack_event_message(msg_type, msg)
                now = time.monotonic()
                last_gaze = now
                if target >= 0 and now >= ignore_until:
                    value = accumulator(pos.timestamp / 1000, pos.mixed_pos)
            if value is not None:
                await session.send(type="dwell", value=value, target=target)

            now_tracking = time.monotonic() - last_gaze < TRACKING_TIMEOUT
            if state == "ready" and now_tracking != tracking:
                tracking = now_tracking
                await session.send(type="tracking", tracking=tracking)

            for msg in await session.messages(timeout=0.02):
                kind = msg and msg.get("type")
                if msg is None or kind == "cancel":
                    return False
                if kind == "finish":
                    return True
                if kind == "reset" and state == "ready":
                    target = int(msg["target"])
                    accumulator.reset()
                    ignore_until = time.monotonic() + RESET_TIME
                    await session.send(type="dwell", value=0.0, target=target)
                elif kind == "target" and state == "ready":
                    await sink.send_multipart(pack_event(_target(msg)))


def _target(msg):
    return TargetEvent(
        timestamp=int(msg["timestamp"]),
        origin=tuple(float(v) for v in msg["origin"]),
        coord=tuple(float(v) for v in msg["coord"]),
        vel=tuple(float(v) for v in msg.get("vel", (0, 0))),
    )


# --- Target recording ------------------------------------------------------


def _recording_settings(start):
    settings = start.get("settings") or {}
    limits = TARGET_RECORDING_LIMITS
    defaults = TARGET_RECORDING_DEFAULTS
    out = {}
    for key in ("rows", "cols", "repeat"):
        out[key] = _whole(settings, key, limits[key], defaults[key])
    for key in ("dwell", "transit", "countdown"):
        out[key] = _number(settings, key, limits[key], defaults[key])
    for key in ("randomize", "fullscreen"):
        out[key] = bool(settings.get(key, defaults[key]))
    return out


def _recording_cameras(session, start):
    """The cameras to record: those named, else every connected one."""
    connected = session.engine.list_cameras()
    if not connected:
        raise InvalidInput("No cameras connected")
    specs = start.get("cameras")
    if specs is None:
        cameras = list(connected)
    else:
        if not isinstance(specs, list) or not specs:
            raise InvalidInput('"cameras" must be a list of cameras')
        cameras = session.find_cameras(specs)
    # The tracking cameras lead
    leading = session.engine.effective_settings().tracking.cameras
    cameras.sort(
        key=lambda camera: next(
            (
                i
                for i, spec in enumerate(leading)
                if spec in (camera.camera_uid, camera.name, camera.path)
            ),
            len(leading),
        )
    )
    return cameras


@router.websocket("/sessions/target-recording")
async def target_recording(websocket: WebSocket):
    """
    One recording of a target sequence, for training the base gaze model:

    client: {type: "start", cameras?, settings?, screen?, extra?}
      cameras: those to record (default: every connected camera); settings:
      the sequence's {rows, cols, repeat, dwell, transit, countdown,
      randomize, fullscreen}, which the client plays (see /meta's
      target_recording for the defaults and limits); screen is what the
      client knows about its screen and window (see describe_screen);
      extra is saved with the recording
    server: {type: "state", state: "acquiring" | "ready"}
    server: {type: "tracking", tracking}  whether a face is being tracked
      (by the first camera)
    client: {type: "target", timestamp, origin, coord, vel}  every frame
    client: {type: "finish"}  the sequence is done
    server: {type: "saved", recording}  the recording, kept in the
      recordings folder (purpose "targets" in its extra info)
    client: {type: "cancel"} (or disconnecting) discards everything
    server: {type: "error", detail}
    """
    await websocket.accept()
    engine = websocket.app.state.engine
    session = Session(websocket, engine, "a target recording")
    await _run_session(websocket, session, _recording_protocol)


async def _recording_protocol(session):
    start = await session.websocket.receive_json()
    if start.get("type") != "start":
        raise InvalidInput('Expected a "start" message')
    settings = _recording_settings(start)
    cameras = await asyncio.to_thread(_recording_cameras, session, start)

    await session.send(type="state", state="acquiring")
    screen = describe_screen(
        start.get("screen"), session.engine.settings.get().screen
    )
    extra = dict(
        purpose="targets",
        screen=screen,
        settings=settings,
        cameras=[camera._asdict() for camera in cameras],
        client=start.get("extra"),
        source="eyetek-api",
    )
    await session.begin(cameras, "record", extra)
    session.start_receiving()

    last_seen = 0
    tracking = None
    state = "acquiring"
    with (
        bus_socket(zmq.SUB, get_event_pub_addr()) as positions,
        bus_socket(zmq.PUB, get_event_sink_addr()) as sink,
    ):
        # Positions only arrive while the camera sees a face
        positions.setsockopt(zmq.SUBSCRIBE, POSITION_EVENT)
        while True:
            new_state, error = session.state()
            if new_state == "error":
                raise EngineError(error)
            if new_state != state:
                state = new_state
                await session.send(type="state", state=state)

            while await positions.poll(0):
                await positions.recv_multipart()
                last_seen = time.monotonic()
            now_tracking = time.monotonic() - last_seen < TRACKING_TIMEOUT
            if state == "ready" and now_tracking != tracking:
                tracking = now_tracking
                await session.send(type="tracking", tracking=tracking)

            finished = False
            for msg in await session.messages(timeout=0.02):
                kind = msg and msg.get("type")
                if msg is None or kind == "cancel":
                    return  # discarded in cleanup
                if kind == "finish":
                    finished = True
                    break
                if kind == "target" and state == "ready":
                    await sink.send_multipart(pack_event(_target(msg)))
            if finished:
                break

    recording = await session.finish_recording()
    session.saved = True
    logger.info("Kept target recording %s", recording.path)
    await session.send(type="saved", recording=recording.model_dump())


# --- Gesture calibration ---------------------------------------------------


def _gesture_settings(start):
    name = start.get("gesture")
    try:
        gesture = Gesture[name]
    except (KeyError, TypeError):
        raise InvalidInput(f"Unknown gesture: {name}")
    if gesture in COMBINED_GESTURES:
        components = " or ".join(g.name for g in COMBINED_GESTURES[gesture])
        raise InvalidInput(
            f"{name} can't be calibrated; calibrate {components} instead"
        )

    # The sweep, as the client plays it; training reads the direction and
    # timing from the recording's settings
    settings = start.get("settings") or {}
    mode = CALIBRATION_DIRECTIONS[gesture]
    if settings.get("mode", mode) != mode:
        raise InvalidInput(f'"mode" must be "{mode}" for {name}')
    limits = GESTURE_CALIBRATION_LIMITS
    out = dict(
        mode=mode,
        repeat=_whole(settings, "repeat", limits["repeat"]),
        pause_dur=_number(settings, "pause_dur", limits["pause_dur"]),
        gest_dur=_number(settings, "gest_dur", limits["gest_dur"]),
        countdown=_number(settings, "countdown", limits["countdown"], 0),
        gesture_type=name,
        fullscreen=bool(
            settings.get(
                "fullscreen", GESTURE_CALIBRATION_DEFAULTS["fullscreen"]
            )
        ),
    )
    if "pause_jitter" in settings:
        out["pause_jitter"] = _number(
            settings, "pause_jitter", limits["pause_jitter"]
        )
    if "pauses" in settings:
        pauses = settings["pauses"]
        if not (
            isinstance(pauses, list)
            and all(isinstance(p, (int, float)) for p in pauses)
        ):
            raise InvalidInput('"pauses" must be a list of numbers')
        out["pauses"] = pauses
    return gesture, out


@router.websocket("/sessions/gesture-calibration")
async def gesture_calibration(websocket: WebSocket):
    """
    One gesture calibration:

    client: {type: "start", camera?, gesture, settings, screen?, extra?,
             activate?, label?}
      settings: the sweep's {mode, repeat, pause_dur, gest_dur, countdown,
      pause_jitter?, pauses?}; mode must be the gesture's direction (see
      /meta); camera defaults to the gesture camera, else the default one;
      activate (default true) makes the retrained model the camera's active
      one; label is saved with it
    server: {type: "state", state: "acquiring" | "ready"}
    server: {type: "tracking", tracking}  whether a face is being tracked
    client: {type: "target", timestamp, origin, coord, vel}  every frame
    client: {type: "finish", train?}  the sweeps are done; with train false,
      the recording is kept for later training (POST
      /gestures/{camera_uid}/train) instead of training now
    server: {type: "recorded", recording}  (train false) the session ends
    server: {type: "training", step, total}  ...
    server: {type: "saved", model}  the camera's new gesture model (its
      active one, unless activate is false)
    client: {type: "cancel"} (or disconnecting) discards everything
    server: {type: "error", detail}
    """
    await websocket.accept()
    engine = websocket.app.state.engine
    session = Session(websocket, engine, "a gesture calibration")
    await _run_session(websocket, session, _gesture_protocol)


async def _gesture_protocol(session):
    start = await session.websocket.receive_json()
    if start.get("type") != "start":
        raise InvalidInput('Expected a "start" message')
    gesture, settings = _gesture_settings(start)
    options = _model_options(start)
    spec = start.get("camera")
    if spec is None:
        cameras = session.engine.effective_settings().gestures.cameras
        spec = cameras[0] if cameras else None
    camera = await asyncio.to_thread(session.find_camera, spec)

    await session.send(type="state", state="acquiring")
    # The screen is kept for reference only: training scales the target's
    # travel to 0..1, so it needn't know the screen's size
    extra = dict(
        screen=start.get("screen"),
        settings=settings,
        camera=camera._asdict(),
        client=start.get("extra"),
        source="eyetek-api",
    )
    await session.begin([camera], "gesture", extra)
    session.start_receiving()

    last_seen = 0
    tracking = None
    state = "acquiring"
    with (
        bus_socket(zmq.SUB, get_event_pub_addr()) as positions,
        bus_socket(zmq.PUB, get_event_sink_addr()) as sink,
    ):
        # Positions only arrive while the camera sees a face
        positions.setsockopt(zmq.SUBSCRIBE, POSITION_EVENT)
        while True:
            new_state, error = session.state()
            if new_state == "error":
                raise EngineError(error)
            if new_state != state:
                state = new_state
                await session.send(type="state", state=state)

            while await positions.poll(0):
                await positions.recv_multipart()
                last_seen = time.monotonic()
            now_tracking = time.monotonic() - last_seen < TRACKING_TIMEOUT
            if state == "ready" and now_tracking != tracking:
                tracking = now_tracking
                await session.send(type="tracking", tracking=tracking)

            finish = None
            for msg in await session.messages(timeout=0.02):
                kind = msg and msg.get("type")
                if msg is None or kind == "cancel":
                    return  # discarded in cleanup
                if kind == "finish":
                    finish = msg
                    break
                if kind == "target" and state == "ready":
                    await sink.send_multipart(pack_event(_target(msg)))
            if finish:
                break

    if not finish.get("train", True):
        recording = await session.finish_recording()
        data = await asyncio.to_thread(
            session.engine.camera_gestures, camera.camera_uid
        )
        kept = [
            r
            for r in data.recordings
            if r.gesture == gesture.name and r.id == recording.id
        ]
        if not kept:
            # Too short to hold a camera frame; discarded in cleanup
            raise EngineError("The recording has no video; record for longer")
        [kept] = kept
        session.saved = True
        logger.info("Kept %s recording %s", gesture.name, recording.path)
        await session.send(type="recorded", recording=kept.model_dump())
        return

    await session.send(type="training", step=0, total=None)
    recording = await session.finish_recording()
    job = await asyncio.to_thread(
        session.engine.train_gestures,
        camera.camera_uid,
        {gesture.name: recording.path},
        **options,
    )
    model = await session.wait_for_job(job)
    session.saved = True
    logger.info("Saved %s gesture model %s", gesture.name, model["id"])
    await session.send(type="saved", model=model)


# --- Camera measurement ----------------------------------------------------


@router.websocket("/sessions/camera-fov")
async def camera_fov(websocket: WebSocket):
    """
    Measure a camera's angles of view with a chessboard of 10 by 7 squares
    (see eyetek.fov), while the client shows the camera's video (/video):

    client: {type: "start", camera?}  camera defaults to the default camera
    server: {type: "state", state: "acquiring" | "ready"}
    server: {type: "progress", found, steady, views, needed}  per frame
      looked at: whether the board was found, and held still (only steady
      views count), and the different views of it so far
    server: {type: "result", fov: {resolution, degrees}, error, views}
      once enough views are in (error: the fit's RMS, in pixels; views:
      those used, after dropping outliers); the session ends. Saving the
      result, as the camera's fov setting (source "chessboard"), is up to
      the client.
    client: {type: "cancel"} (or disconnecting) ends it
    server: {type: "error", detail}
    """
    await websocket.accept()
    engine = websocket.app.state.engine
    session = Session(websocket, engine, "a camera measurement")
    await _run_session(websocket, session, _fov_protocol)


async def _fov_protocol(session):
    start = await session.websocket.receive_json()
    if start.get("type") != "start":
        raise InvalidInput('Expected a "start" message')
    camera = await asyncio.to_thread(session.find_camera, start.get("camera"))

    await session.send(type="state", state="acquiring")
    await session.run_pipeline([camera], FOV_PIPELINE)
    session.start_receiving()

    measurement = FovMeasurement()
    stream = VideoStream(camera.camera_uid)
    ready = False
    looked = 0
    try:
        with bus_socket(zmq.SUB, get_event_pub_addr()) as frames:
            frames.setsockopt(zmq.SUBSCRIBE, CAMERA_FRAME_EVENT)
            while not measurement.done:
                pipeline = session.engine.status().pipeline
                if pipeline.state == "error":
                    raise EngineError(pipeline.error)
                while await frames.poll(0):
                    stream.add(*(await frames.recv_multipart())[:2])
                now = time.monotonic()
                item = (
                    stream.latest() if now - looked >= FOV_INTERVAL else None
                )
                if item is not None:
                    looked = now
                    if not ready:
                        ready = True
                        await session.send(type="state", state="ready")
                    seen = await asyncio.to_thread(measurement.add, item[1])
                    await session.send(
                        type="progress",
                        found=seen != "missing",
                        steady=seen == "steady",
                        views=measurement.views,
                        needed=measurement.views_needed,
                    )
                for msg in await session.messages(timeout=0.05):
                    if msg is None or msg.get("type") == "cancel":
                        return
    finally:
        stream.close()

    fov, error, views = await asyncio.to_thread(measurement.result)
    await session.release()
    logger.info(
        "Measured camera %s: %s (error %.2f px, %d views)",
        camera.name,
        fov["degrees"],
        error,
        views,
    )
    await session.send(
        type="result", fov=fov, error=round(error, 3), views=views
    )
