"""
The Engine: the long-lived core of the Eyetek server.

It owns the event bus for its whole lifetime, runs the tracking pipeline
(one ServerInstance at a time) from a PipelineConfig, supervises the
pipeline's workers, records, runs training jobs, and arbitrates exclusive
sessions such as calibrations. The HTTP API is a thin layer over it.

The legacy ServerManager (server.py) remains for the Qt demo and existing
integrations until they move to the API.
"""

import gc
import logging
import os
import shutil
import threading
import time
import uuid

from copy import deepcopy
from typing import Literal

import zmq

from pydantic import Field

from . import __version__
from .addresses import (
    get_event_sink_addr,
    get_port,
)
from .camera import list_opencv_cameras
from .common import (
    MultiprocMixin,
    get_now_ms,
    get_platform_info,
    get_record_dir,
    mp_context,
)
from .common.multiproc import start_proc
from .config import PipelineConfig, ResponseModel
from .event_proxy import ENGINE_EVENT, EventProxy
from .jobs import JobInfo, JobManager, finetune_tracking, train_gestures
from .messages import EngineEvent
from .pipeline import resolve_pipeline
from .plugin import validate_plugins
from .recorder import OutputRecorder
from .registry import ModelInfo, ModelRegistry
from .relay import PublicEventRelay
from .server import ServerInstance
from .settings import (
    ProfileInfo,
    ProfileNotFound,
    SettingsStore,
    apply_overrides,
    rename_camera_uids,
    system_info,
)
from .uid_migration import find_renames, migrate_camera_uids


logger = logging.getLogger(__name__)


# Seconds to wait for the cameras to deliver frames before giving up
CAMERA_TIMEOUT = 45

# Restart a pipeline whose worker died at most this often...
MAX_RESTARTS = 3
# ...within this many seconds
RESTART_WINDOW = 120

# Seconds to wait for the recorder to write its files
RECORDER_STOP_TIMEOUT = 30

SUPERVISE_INTERVAL = 0.5

PipelineState = Literal["stopped", "starting", "running", "error"]

# start_pipeline's default for overrides and client: keep the current ones
KEEP = object()
RecordingKind = Literal["record", "calib", "gesture"]


class EngineError(RuntimeError):
    """A request the engine can't carry out in its current state."""


class EngineBusy(EngineError):
    """Another session has exclusive control of the engine."""


# --- Status models ---------------------------------------------------------


class CameraModel(ResponseModel):
    index: int
    name: str
    backend_code: int
    backend_name: str
    path: str
    vid: int | None
    pid: int | None
    platform_name: str
    camera_uid: str


class PipelineStatus(ResponseModel):
    state: PipelineState = "stopped"
    error: str | None = None
    config: PipelineConfig | None = None
    started_ms: int | None = None
    cameras: list[CameraModel] = Field(
        default_factory=list, description="Every camera streaming."
    )
    tracking_cameras: list[str] = Field(
        default_factory=list,
        description="UIDs of the cameras tracking with, whose estimates "
        "are combined.",
    )
    models: dict[str, str] = Field(
        default_factory=dict,
        description='Tracking calibration id, or "base", per tracking '
        "camera UID.",
    )
    gesture_cameras: list[str] = Field(
        default_factory=list,
        description="UIDs of the cameras detecting gestures.",
    )
    gesture_model_ids: list[str] = Field(default_factory=list)
    gestures: list[str] = Field(default_factory=list)
    overrides: dict | None = Field(
        default=None,
        description="Settings overrides the pipeline runs with, on top of "
        "the saved settings (only what they change; same shape as the "
        "settings). Null: the saved settings as they are.",
    )
    client: str | None = Field(
        default=None,
        description="Who started the pipeline, as they named themselves "
        "when starting it (e.g. an app and its user).",
    )


class RecordingInfo(ResponseModel):
    id: str
    kind: RecordingKind
    path: str
    started_ms: int
    stopped_ms: int | None = None
    ready: bool = Field(
        default=False, description="Whether data has started arriving."
    )
    extra: dict | None = None


class GestureRecording(ResponseModel):
    gesture: str
    id: str = Field(description="The recording's folder name.")
    created_ms: int | None = None
    trained: bool = Field(
        description="Whether the camera's active gesture model was trained "
        "on this recording."
    )


class CameraGestures(ResponseModel):
    camera_uid: str
    model: ModelInfo | None = Field(
        default=None, description="The camera's active gesture model."
    )
    recordings: list[GestureRecording] = Field(
        default_factory=list,
        description="The newest recording of each gesture, which the next "
        "training uses.",
    )


class SessionInfo(ResponseModel):
    owner: str
    since_ms: int


class Ports(ResponseModel):
    event_sink: int = Field(default_factory=lambda: get_port("event_sink"))
    event_pub: int = Field(default_factory=lambda: get_port("event_pub"))
    public_events: int = Field(
        default_factory=lambda: get_port("public_events")
    )
    video: int = Field(default_factory=lambda: get_port("video"))


class EngineStatus(ResponseModel):
    version: str
    time_ms: int
    public: bool
    pipeline: PipelineStatus
    profile: ProfileInfo = Field(
        description="The active profile, whose settings are in use."
    )
    recording: RecordingInfo | None = None
    session: SessionInfo | None = None
    jobs: list[JobInfo] = Field(
        default_factory=list, description="Running jobs."
    )
    ports: Ports = Field(default_factory=Ports)


class Claim:
    """Exclusive control of the engine, held by a session."""

    def __init__(self, owner):
        self.owner = owner
        self.token = uuid.uuid4().hex
        self.since_ms = get_now_ms()
        # Pipeline to restore on release, with its overrides and client
        self.previous_config = None
        self.previous_overrides = None
        self.previous_client = None
        self.previous_from_settings = False


def _collect_semaphores():
    """
    Finalize discarded multiprocessing events and queues now. Left to a
    later garbage collection, their semaphores can be finalized from inside
    the resource tracker while it registers new ones, which it doesn't
    support ("ResourceTracker called reentrantly ... might leak").
    """
    gc.collect()


class _Recording:
    def __init__(self, info, proc, stop_event, ready_event):
        self.info = info
        self.proc = proc
        self.stop_event = stop_event
        self.ready_event = ready_event


# --- Engine ----------------------------------------------------------------


class Engine(MultiprocMixin):
    def __init__(
        self,
        *args,
        public=False,
        settings=None,
        registry=None,
        list_cameras=None,
        **kwargs,
    ):
        kwargs.setdefault("stop_event", mp_context.Event())
        super().__init__(*args, **kwargs)
        self._public = public
        self.settings = settings or SettingsStore()
        self.registry = registry or ModelRegistry()
        self._list_cameras = list_cameras or list_opencv_cameras
        self.jobs = None  # created on start (needs the log queue)
        # Cameras whose former UIDs have been looked for (see uid_migration)
        self._uids_checked = set()
        self._uid_lock = threading.Lock()

        self._lock = threading.RLock()
        self._emit_lock = threading.Lock()
        self._event_socket = None
        # Settings changes go out as events (needs _emit_lock, above)
        self.settings.on_change = self._on_settings_change

        # Pipeline
        self._instance = None
        self._resolved = None
        self._pipeline = PipelineStatus()
        self._restarts = []  # times of automatic restarts
        # The running pipeline's settings overrides, and who started it
        self._overrides = None
        self._client = None
        # Whether it runs as the settings describe (start_pipeline), so that
        # it follows them when they change, e.g. to another profile's
        self._from_settings = False

        self._recording = None
        self._claim = None
        self._supervisor = None

    @property
    def public(self):
        return self._public

    # --- Lifecycle ----------------------------------------------------------

    def start(self):
        super().start()  # exit stack
        self.jobs = JobManager(
            log_queue=self.log_queue, on_update=self._on_job_update
        )
        self.add_finalizer(self.jobs.shutdown)

        # The event bus, plus its public JSON mirror. Only the mirror follows
        # --public: the bus has no authentication (see addresses.py).
        self.start_thread(EventProxy)
        self.start_thread(PublicEventRelay, public=self._public)

        # Socket for publishing engine events onto the bus
        socket = zmq.Context.instance().socket(zmq.PUB)
        socket.setsockopt(zmq.LINGER, 0)
        socket.connect(get_event_sink_addr())
        self._event_socket = socket
        self.add_finalizer(self._close_event_socket)

        self._supervisor = threading.Thread(
            target=self._supervise, name="engine-supervisor", daemon=True
        )
        self._supervisor.start()
        self.add_finalizer(self._supervisor.join, 5)

        # Stop the pipeline and recording before the bus goes away (the
        # exit stack unwinds in reverse order)
        self.add_finalizer(self._shutdown)

        # Data stored under the connected cameras' former UIDs moves to
        # their present ones
        try:
            self.list_cameras()
        except Exception:
            logger.exception("Couldn't list the cameras")

    def _shutdown(self):
        logger.debug("Shutting down engine")
        with self._lock:
            self._claim = None
            self._stop_recording()
            self._stop_pipeline()
        self.trigger_stop_event()  # stops the bus threads and supervisor

    def _close_event_socket(self):
        with self._emit_lock:
            if self._event_socket is not None:
                self._event_socket.close()
                self._event_socket = None

    # --- Events -------------------------------------------------------------

    def _emit(self, event):
        with self._emit_lock:
            if self._event_socket is None:
                return
            payload = EngineEvent(event).pack()
            self._event_socket.send_multipart([ENGINE_EVENT, payload])

    def _emit_status(self):
        self._emit(dict(type="status", status=self.status().model_dump()))

    def _on_job_update(self, info):
        self._emit(dict(type="job", job=info.model_dump()))

    def _on_settings_change(self, settings):
        """The settings in use changed (see SettingsStore.on_change)."""
        self._emit(
            dict(type="settings", settings=settings.model_dump(mode="json"))
        )

    # --- Status -------------------------------------------------------------

    def status(self):
        recording = self._recording
        if recording is not None:
            recording.info.ready = recording.ready_event.is_set()
        claim = self._claim
        pipeline = self._pipeline.model_copy(deep=True)
        pipeline.overrides = deepcopy(self._overrides)
        pipeline.client = self._client
        return EngineStatus(
            version=__version__,
            time_ms=get_now_ms(),
            public=self._public,
            pipeline=pipeline,
            profile=self.settings.active_profile(),
            recording=recording.info.model_copy() if recording else None,
            session=(
                SessionInfo(owner=claim.owner, since_ms=claim.since_ms)
                if claim
                else None
            ),
            jobs=self.jobs.running() if self.jobs else [],
        )

    def effective_settings(self):
        """The saved settings, with the running pipeline's overrides."""
        return apply_overrides(self.settings.get(), self._overrides)

    def list_cameras(self):
        """Cameras the pipeline can use."""
        return self._cameras()[0]

    def _cameras(self):
        """
        The cameras the pipeline can use, and {former UID: present UID} for
        those just found to have data under former UIDs, which has been
        moved to their present ones (see uid_migration).
        """
        cameras = self._list_cameras()
        return cameras, self._migrate_camera_uids(cameras)

    def _migrate_camera_uids(self, cameras):
        with self._uid_lock:
            new = {c.camera_uid for c in cameras} - self._uids_checked
            if not new:
                return {}
            self._uids_checked |= new
            try:
                instance_uid = get_platform_info()["instance_uid"]
                renames = {
                    old: present
                    for old, present in find_renames(
                        cameras, instance_uid
                    ).items()
                    if present in new
                }
                changed = migrate_camera_uids(
                    renames,
                    self.settings,
                    self.registry,
                    [
                        self.registry.model_dir("tracking"),
                        self.registry.model_dir("gesture"),
                        get_record_dir(),
                    ],
                )
            except Exception:
                logger.exception("Couldn't move data to new camera UIDs")
                return {}
            return renames if changed else {}

    @property
    def is_streaming(self):
        return self._pipeline.state == "running"

    # --- Sessions -----------------------------------------------------------

    def _check_claim(self, claim):
        current = self._claim
        if current is not None and claim is not current:
            raise EngineBusy(f"Eyetek is busy with {current.owner}")

    def claim(self, owner):
        """
        Take exclusive control (e.g. for a calibration). Others' changes are
        refused until release(). The current pipeline is restored then.
        """
        with self._lock:
            self._check_claim(None)
            claim = Claim(owner)
            if self._pipeline.state in ("starting", "running"):
                claim.previous_config = self._pipeline.config
                claim.previous_overrides = self._overrides
                claim.previous_client = self._client
                claim.previous_from_settings = self._from_settings
            self._claim = claim
            logger.info("Engine claimed by %s", owner)
        self._emit_status()
        return claim

    def release(self, claim, restore=True):
        with self._lock:
            if self._claim is not claim:
                return
            self._claim = None
            logger.info("Engine released by %s", claim.owner)
            if restore:
                if claim.previous_config is not None:
                    overrides = claim.previous_overrides
                    try:
                        self._apply(
                            claim.previous_config,
                            apply_overrides(self.settings.get(), overrides),
                        )
                    except Exception:
                        logger.exception("Failed to restore the pipeline")
                    else:
                        self._overrides = overrides
                        self._client = claim.previous_client
                        self._from_settings = claim.previous_from_settings
                else:
                    self._stop_pipeline()
        self._emit_status()

    # --- Pipeline -----------------------------------------------------------

    def apply(self, config, claim=None):
        """
        Run the pipeline described by `config`, (re)starting it if anything
        differs from what is running. The saved settings fill in what it
        leaves out (overrides from start_pipeline no longer apply). Returns
        the engine status.
        """
        if not isinstance(config, PipelineConfig):
            config = PipelineConfig.model_validate(config)
        with self._lock:
            self._check_claim(claim)
            self._apply(config, self.settings.get())
            self._overrides = self._client = None
            self._from_settings = False
        self._emit_status()
        return self.status()

    def start_pipeline(self, overrides=KEEP, client=KEEP, claim=None):
        """
        Run the pipeline described by the settings, with `overrides` (a
        partial settings dict) merged in for this run only: the saved
        settings don't change. `client` names who is starting it, for the
        status. Either one left out keeps the current one (None clears it),
        so that starting again after a settings change keeps the overrides;
        stopping the pipeline clears both.
        """
        with self._lock:
            self._check_claim(claim)
            if overrides is KEEP:
                overrides = self._overrides
            if client is KEEP:
                client = self._client
            overrides = deepcopy(overrides) or None
            settings = apply_overrides(self.settings.get(), overrides)
            self._apply(settings.pipeline_config(), settings)
            self._overrides, self._client = overrides, client
            self._from_settings = True
        self._emit_status()
        return self.status()

    def stop_pipeline(self, claim=None):
        with self._lock:
            self._check_claim(claim)
            self._stop_pipeline()
        self._emit_status()
        return self.status()

    def _stop_pipeline(self):
        self._stop_instance()
        self._pipeline = PipelineStatus()
        self._overrides = self._client = None
        self._from_settings = False

    def _follow_settings(self):
        """
        After the settings changed as a whole (e.g. another profile became
        active), run the pipeline as they now describe, if it's running.
        """
        if self._pipeline.state not in ("starting", "running"):
            return
        try:
            if self._from_settings:
                settings = self.effective_settings()
                self._apply(settings.pipeline_config(), settings)
            else:
                self._apply(self._pipeline.config)
        except Exception as e:
            self._fail(str(e))

    def _apply(self, config, settings=None):
        """
        Run `config`, resolving what it leaves out from `settings` (default:
        the effective settings).
        """
        cameras, renamed = self._cameras()
        if settings is None:
            settings = self.effective_settings()
        elif renamed:
            # Read before the cameras' data moved to their new UIDs
            settings = rename_camera_uids(settings, renamed)
        resolved = resolve_pipeline(
            config, self.registry, settings, cameras=cameras
        )
        running = self._pipeline.state in ("starting", "running")
        if running and resolved == self._resolved:
            self._pipeline.config = config
            return  # nothing to change
        # TODO: apply cheap changes (mixer weights, smoothing, gestures)
        # to the running workers instead of restarting the pipeline
        self._stop_instance()
        self._restarts = []
        self._start_instance(config, resolved)

    def _start_instance(self, config, resolved):
        instance = ServerInstance(
            event_proxy=False,
            log_queue=self.log_queue,
            **resolved.instance_kwargs(),
        )
        logger.info(
            "Starting pipeline: %s",
            ", ".join(
                f"camera {c.name} (model {resolved.models[c.camera_uid]})"
                for c in resolved.tracking_cameras
            ),
        )
        instance.start()
        self._instance = instance
        self._resolved = resolved
        self._pipeline = PipelineStatus(
            state="starting",
            config=config,
            started_ms=get_now_ms(),
            cameras=[c._asdict() for c in resolved.cameras],
            tracking_cameras=[c.camera_uid for c in resolved.tracking_cameras],
            models=dict(resolved.models),
            gesture_cameras=[c.camera_uid for c in resolved.gesture_cameras],
            gesture_model_ids=list(resolved.gesture_model_ids),
            gestures=list(resolved.gestures),
        )

    def _stop_instance(self):
        instance, self._instance = self._instance, None
        self._resolved = None
        if instance is not None:
            logger.info("Stopping pipeline")
            instance.trigger_stop_event()
            instance.stop()  # waits for the workers to exit
            del instance
            _collect_semaphores()

    def _fail(self, error):
        logger.error("Pipeline failed: %s", error)
        self._stop_instance()
        self._pipeline.state = "error"
        self._pipeline.error = error

    def _supervise(self):
        while not self.stop_event.wait(SUPERVISE_INTERVAL):
            try:
                if self._check_pipeline():
                    self._emit_status()
            except Exception:
                logger.exception("Supervisor error")

    def _check_pipeline(self):
        """Watch the pipeline; returns True if its status changed."""
        with self._lock:
            instance = self._instance
            pipeline = self._pipeline
            if instance is None:
                return False

            dead = instance.dead_workers()
            if dead:
                error = "Stopped unexpectedly: " + ", ".join(dead)
                now = time.monotonic()
                self._restarts = [
                    t for t in self._restarts if now - t < RESTART_WINDOW
                ]
                if len(self._restarts) >= MAX_RESTARTS:
                    self._fail(error)
                    return True
                logger.warning("%s; restarting the pipeline", error)
                self._restarts.append(now)
                config, resolved = pipeline.config, self._resolved
                self._stop_instance()
                self._start_instance(config, resolved)
                self._pipeline.error = error  # kept until it runs again
                return True

            if pipeline.state == "starting":
                if instance.is_streaming:
                    pipeline.state = "running"
                    pipeline.error = None
                    logger.info("Pipeline running")
                    return True
                elapsed = (get_now_ms() - pipeline.started_ms) / 1000
                if elapsed > CAMERA_TIMEOUT:
                    self._fail("The camera didn't start. Is it in use?")
                    return True
        return False

    # --- Recording ----------------------------------------------------------

    def _recording_dir(self, kind):
        if kind == "calib":
            return self.registry.model_dir("tracking")
        if kind == "gesture":
            return self.registry.model_dir("gesture")
        return get_record_dir()

    def start_recording(self, kind="record", extra=None, plugins=None,
                        claim=None):  # fmt: skip
        """
        Record the bus (camera video, landmarks, positions, targets, and
        external streams) into a new folder. Returns the recording's info.
        """
        with self._lock:
            self._check_claim(claim)
            if self._recording is not None:
                raise EngineError("Already recording")
            if plugins is None and self._pipeline.config is not None:
                plugins = self._pipeline.config.plugins
            handlers = []
            for plugin_cls in validate_plugins(plugins) if plugins else []:
                handlers += plugin_cls().get_record_handlers()

            started_ms = get_now_ms()
            record_id = f"record_{started_ms}"
            path = os.path.join(self._recording_dir(kind), record_id)
            cameras = self._resolved.cameras if self._resolved else []
            system = system_info(
                self.settings.get(), [c.camera_uid for c in cameras]
            )
            stop_event, ready_event = mp_context.Event(), mp_context.Event()
            proc = start_proc(
                OutputRecorder,
                stop_event=stop_event,
                ready_event=ready_event,
                log_queue=self.log_queue,
                out_path=path,
                handlers=handlers,
                extra=extra,
                cameras=cameras,
                system=system,
            )
            info = RecordingInfo(
                id=record_id,
                kind=kind,
                path=path,
                started_ms=started_ms,
                extra=extra,
            )
            self._recording = _Recording(info, proc, stop_event, ready_event)
        self._emit_status()
        return info.model_copy()

    def stop_recording(self, claim=None):
        """Stop recording (writing the files). Returns the info, or None."""
        with self._lock:
            self._check_claim(claim)
            info = self._stop_recording()
        self._emit_status()
        return info

    def _stop_recording(self):
        recording, self._recording = self._recording, None
        if recording is None:
            return None
        recording.info.ready = recording.ready_event.is_set()
        recording.stop_event.set()
        recording.proc.join(RECORDER_STOP_TIMEOUT)
        if recording.proc.is_alive():
            logger.error("Recorder did not exit; terminating")
            recording.proc.terminate()
            recording.proc.join()
        recording.info.stopped_ms = get_now_ms()
        logger.info("Recording saved: %s", recording.info.path)
        info = recording.info
        del recording
        _collect_semaphores()
        return info

    def discard_recording(self, info):
        """Delete a stopped recording's folder."""
        folder = os.path.dirname(os.path.abspath(info.path))
        if folder != os.path.abspath(self._recording_dir(info.kind)):
            raise EngineError("Not an Eyetek recording")
        if os.path.isdir(info.path):
            shutil.rmtree(info.path)
            logger.info("Discarded recording %s", info.path)

    # --- Profiles -----------------------------------------------------------

    def activate_profile(self, profile_id, claim=None):
        """
        Make a profile the active one. A pipeline that runs as the settings
        describe restarts with the profile's; others re-resolve their
        defaults (e.g. the camera's active calibration) from it.
        """
        with self._lock:
            self._check_claim(claim)
            if profile_id != self.settings.active_profile_id:
                self.settings.activate(profile_id)
                logger.info("Profile %s is active", profile_id)
                self._follow_settings()
            else:
                self.settings.profile(profile_id)  # raises if there's none
        self._emit_status()
        return self.status()

    def create_profile(self, name, profile_id=None, copy_from=None):
        return self.settings.create_profile(name, profile_id, copy_from)

    def rename_profile(self, profile_id, name):
        info = self.settings.rename_profile(profile_id, name)
        if info.active:
            self._emit_status()
        return info

    def delete_profile(self, profile_id, claim=None):
        """Delete a profile. If it's the active one, Default takes over."""
        with self._lock:
            self._check_claim(claim)
            was_active = profile_id == self.settings.active_profile_id
            self.settings.delete_profile(profile_id)
            if was_active:
                self._follow_settings()
        if was_active:
            self._emit_status()

    # --- Training -----------------------------------------------------------

    def _activate_model(self, kind, camera_uid, info, profile_id):
        """Make a new model a camera's active one in a profile."""
        try:
            if kind == "tracking":
                self.settings.set_active_calibration(
                    camera_uid, info.id, profile_id
                )
            else:
                self.settings.set_active_gesture_model(
                    camera_uid, info.id, profile_id
                )
        except ProfileNotFound:
            logger.warning(
                "Profile %s was deleted; %s isn't made active",
                profile_id,
                info.id,
            )
            return
        self._refresh_pipeline()

    def finetune(self, recordings, dwell_time, settings=None,
                 activate=True, label=None):  # fmt: skip
        """
        Start a job that fine-tunes the base model on dwell calibration
        recordings, {camera UID: recording path}: each camera on its own.
        On success each calibration is registered (with `label`, and made
        its camera's active one if `activate`, in the profile that was
        active when the job started); the job's result is {"calibrations":
        [their infos]}, in the recordings' order.
        """
        recordings = dict(recordings)
        camera_uids = list(recordings)
        out_dir = self.registry.model_dir("tracking")
        profile_id = self.settings.active_profile_id

        def on_done(model_paths):
            infos = []
            for camera_uid, model_path in zip(camera_uids, model_paths):
                info = self.registry.register(
                    "tracking",
                    model_path,
                    camera_uid=camera_uid,
                    label=label,
                    settings=settings,
                    recording=os.path.basename(recordings[camera_uid]),
                )
                if activate:
                    self._activate_model(
                        "tracking", camera_uid, info, profile_id
                    )
                infos.append(info.model_dump())
            return dict(calibrations=infos)

        return self.jobs.submit(
            "finetune",
            finetune_tracking,
            dict(
                recordings=recordings,
                out_dir=out_dir,
                dwell_time=dwell_time,
            ),
            params=dict(
                camera_uids=camera_uids,
                recordings=recordings,
                profile=profile_id,
            ),
            on_done=on_done,
        )

    def train_gestures(self, camera_uid, recordings=None, activate=True,
                       label=None):  # fmt: skip
        """
        Start a job that retrains a camera's gesture model: the newest
        recording of each gesture in the gesture directory, plus the given
        `recordings` ({gesture name: path}). One at a time per camera. On
        success the model is registered (with `label`, and made the
        camera's active one if `activate`, in the profile that was active
        when the job started); its info is the job's result.
        """
        gesture_dir = self.registry.model_dir("gesture")
        for job in self.jobs.running():
            if (
                job.kind == "gesture_training"
                and job.params.get("camera_uid") == camera_uid
            ):
                raise EngineBusy("This camera's gestures are being trained")

        profile_id = self.settings.active_profile_id

        def on_done(model_path):
            info = self.registry.register(
                "gesture", model_path, camera_uid=camera_uid, label=label
            )
            if activate:
                self._activate_model("gesture", camera_uid, info, profile_id)
            return info.model_dump()

        return self.jobs.submit(
            "gesture_training",
            train_gestures,
            dict(
                camera_uid=camera_uid,
                recordings=dict(recordings or {}),
                gesture_dir=gesture_dir,
                out_dir=gesture_dir,
            ),
            params=dict(
                camera_uid=camera_uid,
                recordings=recordings or {},
                profile=profile_id,
            ),
            on_done=on_done,
        )

    def camera_gestures(self, camera_uid, profile_id=None):
        """
        A camera's gesture data: its active model (in `profile_id`'s
        settings, default: the active profile's), and the newest recording
        of each gesture with whether that model was trained on it (recordings
        that aren't are waiting for the next training).
        """
        from .gestures.data import find_gesture_recordings

        if profile_id is None:
            settings = self.settings.get()
        else:
            settings = self.settings.settings_of(profile_id)
        model = self.registry.active("gesture", camera_uid, settings)
        in_model = model.recordings if model else {}
        found = find_gesture_recordings(
            camera_uid, self.registry.model_dir("gesture")
        )
        recordings = []
        for gesture, path in found.items():
            record_id = os.path.basename(path)
            try:
                created_ms = int(record_id.rsplit("_", 1)[-1])
            except ValueError:
                created_ms = None
            recordings.append(
                GestureRecording(
                    gesture=gesture.name,
                    id=record_id,
                    created_ms=created_ms,
                    trained=in_model.get(gesture.name) == record_id,
                )
            )
        return CameraGestures(
            camera_uid=camera_uid, model=model, recordings=recordings
        )

    def _refresh_pipeline(self):
        """
        Restart the running pipeline if its models changed (e.g. a new
        active model). A session's pipeline is left alone; the one it
        restores afterwards picks up the change anyway.
        """
        with self._lock:
            if self._claim is not None or self._pipeline.config is None:
                return
            if self._pipeline.state not in ("starting", "running"):
                return
            try:
                self._apply(self._pipeline.config)
            except Exception:
                logger.exception("Failed to refresh the pipeline")
        self._emit_status()
