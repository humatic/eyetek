# import argparse
import logging
import multiprocessing as mp
# import rich
# import sys
# import threading
import time
import zmq

# from contextlib import contextmanager
# from multiprocessing.managers import SharedMemoryManager

from eyetek.common.logging import multiproc_logging
from eyetek.common.multiproc import ZmqProcMethod
from eyetek.common.zmq import ZmqManager


logger = logging.getLogger(__name__)


CAMERA_SINK_ADDR = 'ipc://camera-sink.ipc'
CAMERA_PUB_ADDR = 'ipc://camera-pub.ipc'


class CameraWorker(ZmqProcMethod):

    def __init__(self, *args, cam_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.cam_id = cam_id

    def run(self, zmq_mgr):

        socket = zmq_mgr.connect('PUB', CAMERA_SINK_ADDR)

        while self.keep_running():

            time.sleep(1)
            cam_id = f'cam-{self.cam_id}'.encode()
            socket.send_multipart([cam_id, b'frame'])


class CameraManager(ZmqProcMethod):

    def __init__(self, *args, max_workers=8, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_workers = max_workers

    def run(self, zmq_mgr):

        sink = zmq_mgr.bind('XSUB', CAMERA_SINK_ADDR)
        pub = zmq_mgr.bind('XPUB', CAMERA_PUB_ADDR)
        # zmq.proxy(sink, pub)

        poller = zmq_mgr.get_poller(sink, pub)
        while True:
            events = dict(poller.poll(0.1))
            if sink in events:
                pub.send_multipart(sink.recv_multipart())
            if pub in events:
                # Subscriptions must be passed upstream with xsub/xpub proxy
                sink.send_multipart(pub.recv_multipart())


def test():

    log_kwargs = dict(
        verbose=True,
        file_name='main.log',
        app_dir='/home/rtaylor/Desktop/log_temp',
        )

    with multiproc_logging(**log_kwargs) as log_queue:

        stop_event = mp.Event()
        shared_kwargs = dict(
            log_queue=log_queue,
            stop_event=stop_event,
            )

        proc_arr = []
        for i in range(3):
            proc = CameraWorker.start_proc(cam_id=i, **shared_kwargs)
            proc_arr.append(proc)

        proc_arr.append(CameraManager.start_proc(**shared_kwargs))

        try:
            with ZmqManager() as zmq_mgr:
                socket = zmq_mgr.connect(zmq.SUB, CAMERA_PUB_ADDR)
                # socket = zmq_mgr.bind(zmq.SUB, CAMERA_SINK_ADDR)
                socket.setsockopt(zmq.SUBSCRIBE, b'')

                while True:
                    if socket.poll(1000):
                        msg = socket.recv_multipart()
                        print(msg)

        except KeyboardInterrupt:
            pass
        finally:
            stop_event.set()
            for proc in proc_arr:
                proc.join()

    print('DONE')


if __name__ == '__main__':
    test()
