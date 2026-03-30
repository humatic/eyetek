import argparse
import json
import logging
import multiprocessing as mp
import multiprocessing.synchronize
import os
import rich
import sys
import threading
import time

# from contextlib import contextmanager
from functools import wraps
from typing import NamedTuple

from eyetek.common import (
    MainProgram, MultiprocMixin, get_now_ms, get_record_dir)

from . import __version__
from .addresses import (
    SINGLETON_PORT,
    EVENT_SINK_PORT,
    EVENT_PUB_PORT,
    get_web_api_addr,
    )
from .api import threaded_web_server
from .assets import get_base_model_path
from .camera import CameraWorker, list_opencv_cameras
from .event_proxy import EventProxy
from .inference import InferenceWorker
from .landmarker import LandmarkWorker
from .recorder import OutputRecorder, validate_out_path
from .video_broadcast import VideoBroadcast


logger = logging.getLogger(__name__)


def new_record_path():
    record_dir = get_record_dir()
    return os.path.join(record_dir, f'record_{get_now_ms()}')


class RecorderEvents(NamedTuple):
    stop_event: multiprocessing.synchronize.Event
    ready_event: multiprocessing.synchronize.Event


class ServerInstance(MultiprocMixin):

    """
    Create and run a single instance of the full ensemble of worker
    processes/ threads required for the camera-landmark-inference pipeline.
    """

    def __init__(
            self,
            *args,
            public=True,
            cameras=None,
            model_path=None,
            landmark_kwargs=None,
            inference_kwargs=None,
            broadcast_video=False,
            **kwargs,
            ):

        # Workers require a process-safe "stop event" to know when to shutdown.
        # The event can be provided externally or auto-created here. Either
        # way, the calling process is responsible for triggering the event.
        # Use `trigger_stop_event` when utilizing the auto-created event.
        kwargs.setdefault('stop_event', mp.Event())
        super().__init__(*args, **kwargs)

        self._public = public

        self._cameras = cameras or []  # CameraInfo objects
        self._camera_ready_events = [mp.Event() for _ in self._cameras]

        self._enable_landmark = landmark_kwargs is not False
        self._landmark_kwargs = landmark_kwargs or dict()

        self._enable_inference = inference_kwargs is not False
        self._inference_kwargs = inference_kwargs or dict(
            model_path=model_path)

        self._enable_video_broadcast = broadcast_video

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
        return event and event.is_set()

    def trigger_stop_event(self):
        self.stop_record()
        super().trigger_stop_event()

    # def stop(self, **kwargs):
    #     super.stop(**kwargs)

    def start(self):

        # Same instance cannot be started multiple times
        if self.stop_event.is_set():
            raise RuntimeError('ServerInstance cannot be started again')

        # Start new exit stack
        self.start_exit_stack()

        # Start event proxy that publishes all events over a single socket
        self.start_thread(EventProxy, public=self._public)

        # Start camera procs and camera manager thread
        for info, event in zip(self._cameras, self._camera_ready_events):
            # Note that the buffer should be started BEFORE any consumers,
            # otherwise we may see multiproc "resource_tracker" warnings
            # during shutdown due to bad order of operations.
            self.start_proc(CameraWorker, cam_info=info, ready_event=event)

        # Start mediapipe-based landmarker
        if self._enable_landmark:
            self.start_proc(LandmarkWorker, **self._landmark_kwargs)

        # Start inference manager that produces screen coord predictions
        if self._enable_inference:
            self.start_proc(InferenceWorker, **self._inference_kwargs)

        # Start video broadcast thread
        if self._enable_video_broadcast:
            self.start_thread(VideoBroadcast, public=self._public)

    def start_record(self, out_path=None, extra=None):

        if self._recorder_events:
            raise RuntimeError('Server already recording')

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
                    'Extra context for recording is not JSON serializable')

        # Kick off new OutputRecorder with its own stop event for greater
        # control (e.g. we can start/stop stream recording multiple times)
        events = RecorderEvents(mp.Event(), mp.Event())
        self._recorder_proc = self.start_proc(
            OutputRecorder,
            stop_event=events.stop_event,
            ready_event=events.ready_event,
            out_path=out_path,
            extra=extra,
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

    def __init__(self, log_queue, public=True):
        self._log_queue = log_queue
        self._public = public
        self._instance = None

    def cleanup(self):
        logger.debug('Cleaning up server manager')
        self.stop_calibrate()
        self.stop_record()
        self.stop_stream()

    @property
    def is_streaming(self):
        return self._instance and self._instance.is_streaming

    @property
    def is_recording(self):
        return self._instance and self._instance.is_recording

    def get_status(self):
        return dict(
            time=get_now_ms(),
            streaming=self.is_streaming,
            recording=self.is_recording,
            calibrating=False,
            calib_progress=None,
            event_port=EVENT_PUB_PORT,
            sink_port=EVENT_SINK_PORT,
            )

    @threadsafe
    def start_stream(self, cameras=None, model_path=None):

        # Only one instance at a time
        if self._instance:
            raise RuntimeError('Server already started')

        # TODO
        cameras = cameras or list_opencv_cameras(log=True)
        model_path = model_path or get_base_model_path()
        broadcast_video = True

        self._instance = ServerInstance(
            log_queue=self._log_queue,
            cameras=cameras,
            model_path=model_path,
            public=self._public,
            broadcast_video=broadcast_video,
            )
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
            raise RuntimeError('Server not started')
        return self._instance.start_record(**kwargs)

    @threadsafe
    def stop_record(self):
        if self._instance:
            self._instance.stop_record()

    @threadsafe
    def start_calibrate(self):
        rich.print('[red]TODO[/red]')

    @threadsafe
    def stop_calibrate(self):
        rich.print('[red]TODO[/red]')

    # def report_context(self):
    #     # This may need to be handled by ZMQ_PULL
    #     rich.print('[red]TODO[/red]')


class ServerMixin:

    def init_server_manager(self, public=True):
        """
        Create and return a new ServerManager object. Register its cleanup
        function to be called upon program shutdown.
        """
        manager = ServerManager(log_queue=self.log_queue, public=public)
        self.add_finalizer(manager.cleanup)
        return manager

    def start_web_server(self, server_manager, port=None, public=True):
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

        parser = argparse.ArgumentParser('eyetek-server')
        # parser.add_argument(
        #     '--broadcast',
        #     action='store_true',
        #     help='enable video broadcasting')
        parser.add_argument(
            '-v', '--verbose',
            action='store_true',
            help='enable verbose output')
        parser.add_argument('--version', action='version', version=__version__)

        return parser

    def run(self, zmq_mgr, args=None):

        # Assert single instance of server running
        self.single_instance()

        # Start API web server
        manager = self.init_server_manager()
        self.start_web_server(manager)

        # Run until SIGINT
        while True:
            time.sleep(1)


def main():
    mp.set_start_method('spawn')
    prog = ServerProgram()
    sys.exit(prog())


if __name__ == '__main__':
    from .api import get_api_client

    host = 'http://localhost:8080'
    with get_api_client(host) as api:

        # response = api.get_status()
        # rich.print(response)

        # response = api.get_platform_info()
        # rich.print(response)

        # response = api.list_cameras()
        # rich.print(response)

        # response = api.list_models()
        # rich.print(response)

        response = api.start_stream()

        # response = api.start_record({})
        # print(response)
        # time.sleep(10)
        # response = api.stop_record()
        # time.sleep(2)
        # response = api.stop_stream()
