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
    )
from .landmarker import LandmarkWorker


logger = logging.getLogger(__name__)


SINGLETON_PORT = 81234


class ServerProgram(MainProgram):

    def run(self, zmq_mgr, args=None):

        self.single_instance(SINGLETON_PORT)

        self.start_thread(CameraManager)
        self.start_proc(LandmarkWorker)
        for i in range(3):
            self.start_proc(CameraWorker, cam_id=i)

        socket = zmq_mgr.connect(zmq.SUB, CAMERA_PUB_ADDR)
        # socket = zmq_mgr.bind(zmq.SUB, CAMERA_SINK_ADDR)
        socket.setsockopt(zmq.SUBSCRIBE, b'')

        while True:
            if socket.poll(1000):
                msg = socket.recv_multipart()
                print(msg)


# def test():

#     log_kwargs = dict(
#         verbose=True,
#         file_name='main.log',
#         app_dir='/home/rtaylor/Desktop/log_temp',
#         )

#     with multiproc_logging(**log_kwargs) as log_queue:

#         stop_event = mp.Event()
#         shared_kwargs = dict(
#             log_queue=log_queue,
#             stop_event=stop_event,
#             )

#         thread_arr = [
#             CameraManager.start_thread(**shared_kwargs),
#             # CameraManager.start_proc(**shared_kwargs),
#             ]

#         proc_arr = []
#         for i in range(3):
#             proc = CameraWorker.start_proc(cam_id=i, **shared_kwargs)
#             proc_arr.append(proc)

#         proc_arr += [
#             LandmarkWorker.start_proc(**shared_kwargs)
#             ]

#         try:
#             with ZmqManager() as zmq_mgr:
#                 socket = zmq_mgr.connect(zmq.SUB, CAMERA_PUB_ADDR)
#                 # socket = zmq_mgr.bind(zmq.SUB, CAMERA_SINK_ADDR)
#                 socket.setsockopt(zmq.SUBSCRIBE, b'')

#                 while True:
#                     if socket.poll(1000):
#                         msg = socket.recv_multipart()
#                         print(msg)

#         except KeyboardInterrupt:
#             pass

#         finally:
#             stop_event.set()
#             for thread in thread_arr:
#                 thread.join()
#             for proc in proc_arr:
#                 proc.join()

#     print('DONE')


if __name__ == '__main__':
    # test()
    prog = ServerProgram()
    prog()
