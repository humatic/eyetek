# import argparse
import logging
import multiprocessing as mp
# import rich
import sys

from eyetek.common.multiproc import MainProgram

from .addresses import SINGLETON_PORT
from .camera import (
    CAMERA_PUB_ADDR,
    CameraWorker,
    CameraManager,
    ShmCameraBuffer,
    unpack_frame_header,
    list_opencv_cameras,
    )
from .landmarker import LandmarkWorker


logger = logging.getLogger(__name__)


class ServerMixin:

    def create_camera_buffer(self):
        shm = self.enter_context(ShmCameraBuffer(create=True))
        logging.debug('Created shared camera buffer: %s', shm.name)
        return shm

    def init_server(self, zmq_mgr):

        # Assert single instance of server
        self.single_instance(SINGLETON_PORT)

        # List available cameras
        cameras = list_opencv_cameras()
        # print(cameras)

        # Start camera procs and camera manager thread
        self.start_thread(CameraManager)
        for i, info in enumerate(cameras):
            # Note that the buffer should be started BEFORE any consumers,
            # otherwise we may see multiproc "resource_tracker" warnings
            # during shutdown due to bad order of operations.
            shm = self.create_camera_buffer()
            self.start_proc(CameraWorker, cam_info=info, shm_id=shm.name)

        # Start mediapipe-based landmarker
        self.start_proc(LandmarkWorker)


class ServerProgram(ServerMixin, MainProgram):

    def run(self, zmq_mgr, args=None):

        self.init_server(zmq_mgr)
        cam_socket = zmq_mgr.subscribe(CAMERA_PUB_ADDR)
        while True:
            if cam_socket.poll(1000):
                parts = cam_socket.recv_multipart()
                cam_id, header = parts

                header = unpack_frame_header(header)

                print(cam_id, header)


def main():
    mp.set_start_method('spawn')
    prog = ServerProgram()
    sys.exit(prog())
