# import argparse
import logging
# import rich
import zmq

# from contextlib import ExitStack, contextmanager
# from multiprocessing.managers import SharedMemoryManager

from eyetek.common.multiproc import MainProgram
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


SINGLETON_PORT = 81234


class ServerProgram(MainProgram):

    def create_camera_buffer(self):
        shm = self.enter_context(ShmCameraBuffer(create=True))
        logging.debug('Created shared camera buffer: %s', shm.name)
        return shm

    def run(self, zmq_mgr, args=None):

        self.single_instance(SINGLETON_PORT)

        self.start_thread(CameraManager)
        self.start_proc(LandmarkWorker)

        # List available cameras
        cameras = list_opencv_cameras(allow_dups=False)

        print(cameras)

        for i, info in enumerate(cameras):
            shm = self.create_camera_buffer()
            self.start_proc(CameraWorker, cam_info=info, shm_id=shm.name)

        socket = zmq_mgr.connect(zmq.SUB, CAMERA_PUB_ADDR)
        # socket = zmq_mgr.bind(zmq.SUB, CAMERA_SINK_ADDR)
        socket.setsockopt(zmq.SUBSCRIBE, b'')

        while True:
            if socket.poll(1000):
                parts = socket.recv_multipart()
                cam_id, header = parts

                header = unpack_frame_header(header)

                print(cam_id, header)


if __name__ == '__main__':
    prog = ServerProgram()
    prog()
