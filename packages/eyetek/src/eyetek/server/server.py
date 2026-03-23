# import argparse
import logging
import multiprocessing as mp
# import rich
import sys

from eyetek.common import MainProgram

from .addresses import SINGLETON_PORT, EVENT_PUB_ADDR
from .api import threaded_web_server
from .camera import CameraWorker, list_opencv_cameras
from .event_proxy import EventProxy
from .inference import InferenceManager
from .landmarker import LandmarkWorker


logger = logging.getLogger(__name__)


class ServerMixin:

    def start_web_server(self):
        self.enter_context(threaded_web_server())

    def init_server(self, zmq_mgr):

        # Assert single instance of server
        self.single_instance(SINGLETON_PORT)

        # List available cameras
        cameras = list_opencv_cameras(log=True)
        # print(cameras)

        # Start event proxy that publishes all events over a single socket
        self.start_thread(EventProxy)

        # Start camera procs and camera manager thread
        # self.start_thread(CameraManager)
        for i, info in enumerate(cameras):
            # Note that the buffer should be started BEFORE any consumers,
            # otherwise we may see multiproc "resource_tracker" warnings
            # during shutdown due to bad order of operations.
            self.start_proc(CameraWorker, cam_info=info)

        # Start mediapipe-based landmarker
        self.start_proc(LandmarkWorker)

        # Start inference manager that produces screen coord predictions
        self.start_proc(InferenceManager)



        self.start_web_server()


class ServerProgram(ServerMixin, MainProgram):

    def run(self, zmq_mgr, args=None):

        self.init_server(zmq_mgr)
        socket = zmq_mgr.subscribe(EVENT_PUB_ADDR)
        while True:
            if socket.poll(1000):
                parts = socket.recv_multipart()
                print(parts)


def main():
    mp.set_start_method('spawn')
    prog = ServerProgram()
    sys.exit(prog())
