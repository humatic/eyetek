# import argparse
import logging
import multiprocessing as mp
import rich
import sys

from eyetek.common import MainProgram, MultiprocMixin, get_now_ms

from .addresses import SINGLETON_PORT, EVENT_PUB_ADDR
from .api import threaded_web_server
from .assets import get_base_model_path
from .camera import CameraWorker, list_opencv_cameras
from .event_proxy import EventProxy
from .inference import InferenceWorker
from .landmarker import LandmarkWorker


logger = logging.getLogger(__name__)


class ServerInstance(MultiprocMixin):

    """
    Create and run a single instance of the full ensemble of worker
    processes/ threads required for the camera-landmark-inference pipeline.
    """

    def __init__(
            self,
            *args,
            cameras=None,
            model_path=None,
            landmark_kwargs=None,
            inference_kwargs=None,
            record_kwargs=False,
            **kwargs,
            ):

        # Workers require a process-safe "stop event" to know when to shutdown.
        # The event can be provided externally or auto-created here. Either
        # way, the calling process is responsible for triggering the event.
        # Use `trigger_stop_event` when utilizing the auto-created event.
        kwargs.setdefault('stop_event', mp.Event())
        super().__init__(*args, **kwargs)

        self._cameras = cameras or []  # CameraInfo objects

        self._enable_landmark = landmark_kwargs is not False
        self._landmark_kwargs = landmark_kwargs or dict()

        self._enable_inference = inference_kwargs is not False
        self._inference_kwargs = inference_kwargs or dict(
            model_path=model_path)

        self._enable_record = record_kwargs is not False
        self._record_kwargs = record_kwargs or dict()

    def stop(self):
        self.stop_exit_stack()

    def start(self):

        # Start new exit stack
        self.start_exit_stack()

        # Start event proxy that publishes all events over a single socket
        self.start_thread(EventProxy)

        # Start camera procs and camera manager thread
        for i, info in enumerate(self._cameras):
            # Note that the buffer should be started BEFORE any consumers,
            # otherwise we may see multiproc "resource_tracker" warnings
            # during shutdown due to bad order of operations.
            self.start_proc(CameraWorker, cam_info=info)

        # Start mediapipe-based landmarker
        if self._enable_landmark:
            self.start_proc(LandmarkWorker, **self._landmark_kwargs)

        # Start inference manager that produces screen coord predictions
        if self._enable_inference:
            self.start_proc(InferenceWorker, **self._inference_kwargs)


class ServerManager:

    def get_status(self):
        return dict(
            time=get_now_ms(),
            running=False,  # TODO
            recording=False,
            calibrating=False,
            calib_progress=None,
            )

    def start_server(self):
        rich.print('[red]TODO[/red]')

    def stop_server(self):
        rich.print('[red]TODO[/red]')

    def start_record(self):
        rich.print('[red]TODO[/red]')

    def stop_record(self):
        rich.print('[red]TODO[/red]')

    def start_calibrate(self):
        rich.print('[red]TODO[/red]')

    def stop_calibrate(self):
        rich.print('[red]TODO[/red]')

    def report_context(self):
        # This may need to be handled by ZMQ_PULL
        rich.print('[red]TODO[/red]')


class ServerMixin:

    def init_server(self, zmq_mgr):

        # Assert that only a single instance is running at a time
        self.single_instance(SINGLETON_PORT)

        # List available cameras
        cameras = list_opencv_cameras(log=True)
        model_path = get_base_model_path()

        server = ServerInstance(
            stop_event=self.stop_event,
            log_queue=self.log_queue,
            cameras=cameras,
            model_path=model_path,
            )
        server.start()
        self.add_finalizer(server.stop)


class ServerProgram(ServerMixin, MainProgram):

    def start_web_server(self):
        self.enter_context(threaded_web_server(
            init_state=dict(server_manager=ServerManager()),
            ))

    def run(self, zmq_mgr, args=None):

        self.start_web_server()

        self.init_server(zmq_mgr)
        socket = zmq_mgr.subscribe(EVENT_PUB_ADDR)
        while True:
            if socket.poll(1000):
                parts = socket.recv_multipart()
                # print(parts)


def main():
    mp.set_start_method('spawn')
    prog = ServerProgram()
    sys.exit(prog())
