import argparse
import json
import logging
import multiprocessing as mp
import multiprocessing.synchronize
import os
import sys
import threading
import time

# from contextlib import contextmanager
from copy import deepcopy
from functools import wraps
from typing import NamedTuple

from eyetek.common import (
    MainProgram,
    MultiprocMixin,
    get_now_ms,
    mp_context,
    get_record_dir,
)

from . import __version__
from .addresses import (
    SINGLETON_PORT,
    EVENT_SINK_PORT,
    EVENT_PUB_PORT,
    VIDEO_BROADCAST_PORT,
    get_web_api_addr,
)
from .api import threaded_web_server
from .camera import CameraWorker, CameraInfo, find_camera
from .event_proxy import EventProxy
from .inference import InferenceWorker
from .landmarker import LandmarkWorker
from .model.finetuner import DwellFinetuner
from .plugin import validate_plugins
from .recorder import OutputRecorder, validate_out_path
from .video_broadcast import VideoBroadcast


logger = logging.getLogger(__name__)


def new_record_path():
    record_dir = get_record_dir()
    return os.path.join(record_dir, f"record_{get_now_ms()}")


class RecorderEvents(NamedTuple):
    stop_event: multiprocessing.synchronize.Event
    ready_event: multiprocessing.synchronize.Event


def _validate_camera_list(cameras):
    if isinstance(cameras, (CameraInfo, str, int)):
        cameras = [cameras]
    if not isinstance(cameras, (list, tuple)):
        raise TypeError("Invalid camera list")
    validated = []
    for i, cam in enumerate(cameras):
        # Raises ValueError if camera invalid
        validated.append(find_camera(cam))
    return validated


class ServerInstance(MultiprocMixin):
    """
    Create and run a single instance of the full ensemble of worker
    processes/ threads required for the camera-landmark-inference pipeline.
    """

    def __init__(
        self,
        *args,
        public=False,
        cameras=None,
        landmark_kwargs=None,
        inference_kwargs=None,
        broadcast_video=False,
        plugins=None,
        event_proxy=True,
        **kwargs,
    ):

        # Workers require a process-safe "stop event" to know when to shutdown.
        # The event can be provided externally or auto-created here. Either
        # way, the calling process is responsible for triggering the event.
        # Use `trigger_stop_event` when utilizing the auto-created event.
        kwargs.setdefault("stop_event", mp_context.Event())
        super().__init__(*args, **kwargs)

        self._public = public

        # The event proxy (bus) can instead be owned by the caller, e.g. the
        # Engine, which keeps it running across pipeline restarts
        self._enable_event_proxy = event_proxy

        # Workers started by this instance: (name, process or thread)
        self._workers = []

        self._cameras = _validate_camera_list(cameras or [])  # CameraInfo list
        self._camera_ready_events = [mp_context.Event() for _ in self._cameras]

        self._enable_landmark = landmark_kwargs is not False
        self._landmark_kwargs = landmark_kwargs or dict()

        self._enable_inference = inference_kwargs is not False
        self._inference_kwargs = inference_kwargs or dict()

        self._enable_video_broadcast = broadcast_video
        self._video_broadcast_ready_event = mp_context.Event()

        self._plugins = validate_plugins(plugins) if plugins else []

        self._recorder_proc = None
        self._recorder_events = None

    @property
    def is_streaming(self):
        if not self._cameras:
            return False
        return all(e.is_set() for e in self._camera_ready_events)

    @property
    def is_recording(self):
        event = self._recorder_events and self._recorder_events.ready_event
        return bool(event and event.is_set())

    @property
    def is_broadcasting_video(self):
        return self._video_broadcast_ready_event.is_set()

    @property
    def cameras(self):
        return list(self._cameras)

    def dead_workers(self):
        """Names of workers that have stopped (while the instance hasn't)."""
        if self.stop_event.is_set():
            return []
        return [name for name, w in self._workers if not w.is_alive()]

    def trigger_stop_event(self):
        self.stop_record()
        super().trigger_stop_event()

    def _start_worker(self, name, start_meth, meth_cls, **kwargs):
        worker = start_meth(meth_cls, **kwargs)
        self._workers.append((name, worker))
        return worker

    def start(self):

        # Same instance cannot be started multiple times
        if self.stop_event.is_set():
            raise RuntimeError("ServerInstance cannot be started again")

        # Start new exit stack
        self.start_exit_stack()

        # Start event proxy that publishes all events over a single socket
        if self._enable_event_proxy:
            self._start_worker(
                "event_proxy",
                self.start_thread,
                EventProxy,
                public=self._public,
            )

        # Start camera procs and camera manager thread
        if not self._cameras:
            logger.warning("No cameras configured")
        for info, event in zip(self._cameras, self._camera_ready_events):
            # Note that the buffer should be started BEFORE any consumers,
            # otherwise we may see multiproc "resource_tracker" warnings
            # during shutdown due to bad order of operations.
            self._start_worker(
                f"camera {info.name}",
                self.start_proc,
                CameraWorker,
                cam_info=info,
                ready_event=event,
            )

        # Start mediapipe-based landmarker
        if self._enable_landmark:
            self._start_worker(
                "landmarker",
                self.start_proc,
                LandmarkWorker,
                **self._landmark_kwargs,
            )
        else:
            logger.info("Landmarker disabled")

        # Start inference manager that produces screen coord predictions
        if self._enable_inference:
            self._start_worker(
                "inference",
                self.start_proc,
                InferenceWorker,
                **self._inference_kwargs,
            )
        else:
            logger.info("Inferencer disabled")

        # Start video broadcast thread
        if self._enable_video_broadcast:
            self._start_worker(
                "video_broadcast",
                self.start_thread,
                VideoBroadcast,
                public=self._public,
                ready_event=self._video_broadcast_ready_event,
            )
        else:
            logger.info("Video broadcast disabled")

    def start_record(self, out_path=None, extra=None):

        if self._recorder_events:
            raise RuntimeError("Server already recording")

        # Auto-gen output path if not provided
        if not out_path:
            out_path = new_record_path()
        out_path = validate_out_path(out_path)

        # Optional extra context to include in save folder (JSON file)
        if extra:
            try:
                json.dumps(extra)
            except TypeError:
                raise RuntimeError(
                    "Extra context for recording is not JSON serializable"
                )

        # Get record handlers from plugins, if any
        handlers = []
        for plugin_cls in self._plugins:
            plugin = plugin_cls()
            handlers += plugin.get_record_handlers()

        # Kick off new OutputRecorder with its own stop event for greater
        # control (e.g. we can start/stop stream recording multiple times)
        events = RecorderEvents(mp_context.Event(), mp_context.Event())
        self._recorder_proc = self.start_proc(
            OutputRecorder,
            stop_event=events.stop_event,
            ready_event=events.ready_event,
            out_path=out_path,
            handlers=handlers,
            extra=extra,
            cameras=self._cameras,
        )
        self._recorder_events = events

        return out_path

    def stop_record(self, timeout=None):
        if self._recorder_events:
            self._recorder_events.stop_event.set()
            self._recorder_proc.join(timeout)
            self._recorder_proc = None
            self._recorder_events = None


def threadsafe(f):
    """Decorator for enhancing thread-safety of ServerManager methods."""

    @wraps(f)
    def wrapper(self, *args, **kwds):
        with self._lock:
            return f(self, *args, **kwds)

    return wrapper


class ServerManager:
    _lock = threading.Lock()

    def __init__(self, log_queue, defaults=None):
        self._log_queue = log_queue
        self._defaults = deepcopy(defaults or {})
        self._instance = None
        self._finetuner = None

    def cleanup(self):

        # TODO: don't use threadsafe locks here

        logger.debug("Cleaning up server manager")
        self.stop_calibrate()
        self.stop_record()
        self.stop_stream()

    @property
    def is_streaming(self):
        return bool(self._instance and self._instance.is_streaming)

    @property
    def is_recording(self):
        return bool(self._instance and self._instance.is_recording)

    @property
    def is_broadcasting_video(self):
        return bool(self._instance and self._instance.is_broadcasting_video)

    def get_status(self):
        return dict(
            time=get_now_ms(),
            streaming=self.is_streaming,
            recording=self.is_recording,
            broadcasting=self.is_broadcasting_video,
            calibrating=False,
            calib_progress=None,
            event_port=EVENT_PUB_PORT,
            sink_port=EVENT_SINK_PORT,
            video_port=VIDEO_BROADCAST_PORT,
        )

    @threadsafe
    def start_stream(self, **kwargs):
        # kwargs are passed directly to ServerInstance

        # Only one instance at a time
        if self._instance:
            raise RuntimeError("Server already started")

        # Update default settings with new kwargs
        new_kwargs = deepcopy(self._defaults)
        new_kwargs.update(log_queue=self._log_queue, **kwargs)

        # Instantiate and start server
        self._instance = ServerInstance(**new_kwargs)
        self._instance.start()

    @threadsafe
    def stop_stream(self):
        if self._instance:
            self._instance.trigger_stop_event()
            self._instance.stop()  # waits until cleanup complete
            self._instance = None

    @threadsafe
    def start_record(self, **kwargs):
        if not self._instance:
            raise RuntimeError("Server not started")
        return self._instance.start_record(**kwargs)

    @threadsafe
    def stop_record(self):
        if self._instance:
            self._instance.stop_record()

    @threadsafe
    def start_calibrate(
        self, data_paths=None, out_model_path=None, prog_queue=None, **kwargs
    ):

        if self._finetuner:
            if self._finetuner.is_alive():
                raise RuntimeError("Calibration in progress")
            self._finetuner.stop()
            self._finetuner = None

        def callback(result, **kwargs):
            step = result.epoch
            total = result.max_epochs
            value = round(100 * (step + 1) / total)
            loss = result.train_results[-1].loss.item()
            logger.info("Calibration %i%% done; %0.3f loss", value, loss)
            if prog_queue:
                prog_queue.put_nowait((step, total))

        kwargs.setdefault("callback", callback)

        self._finetuner = DwellFinetuner(data_paths, out_model_path, **kwargs)
        self._finetuner.start()

    @threadsafe
    def stop_calibrate(self):
        # rich.print('[red]stop_calibrate[/red]')
        # Clean up finetuning routine (force stopping if necessary)
        if self._finetuner:
            self._finetuner.stop()
            self._finetuner = None


def add_public_argument(parser):
    parser.add_argument(
        "--public",
        action="store_true",
        help="listen on all network interfaces instead of localhost only "
        "(no authentication yet; use on trusted networks only)",
    )


def warn_if_public(public):
    if public:
        logger.warning(
            "Listening on all network interfaces without authentication. "
            "Anyone on this network can control Eyetek and send it events."
        )


class ServerMixin:
    def init_server_manager(self, **defaults):
        """
        Create and return a new ServerManager object. Register its cleanup
        function to be called upon program shutdown. Keyword arguments are
        passed to new ServerInstance objects.
        """
        manager = ServerManager(log_queue=self.log_queue, defaults=defaults)
        self.add_finalizer(manager.cleanup)
        return manager

    def start_web_server(self, server_manager, port=None, public=False):
        """
        Start the API web server. It will automatically exit upon program
        shutdown.
        """
        assert isinstance(server_manager, ServerManager)
        addr = get_web_api_addr(port=port, public=public)
        init_state = dict(server_manager=server_manager)
        self.enter_context(threaded_web_server(addr, init_state=init_state))

    def single_instance(self, port=None):
        """Assert that only a single instance is running at a time."""
        super().single_instance(port or SINGLETON_PORT)


class ServerProgram(ServerMixin, MainProgram):
    def get_arg_parser(self):

        parser = argparse.ArgumentParser("eyetek-server")
        # parser.add_argument(
        #     '--broadcast',
        #     action='store_true',
        #     help='enable video broadcasting')
        add_public_argument(parser)
        parser.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="enable verbose output",
        )
        parser.add_argument("--version", action="version", version=__version__)

        return parser

    def run(self, zmq_mgr, args=None):

        # Assert single instance of server running
        self.single_instance()

        # Start API web server
        public = getattr(args, "public", False)
        warn_if_public(public)
        manager = self.init_server_manager(public=public)
        self.start_web_server(manager, public=public)

        # Run until SIGINT
        while not self.stop_event.is_set():
            time.sleep(1)


def main():
    mp.set_start_method("spawn")
    prog = ServerProgram()
    sys.exit(prog())


if __name__ == "__main__":
    main()
