import logging
# import rich
import time

# from contextlib import ExitStack, contextmanager
# from multiprocessing.managers import SharedMemoryManager

from eyetek.common.multiproc import ZmqProcMethod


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

        logger.debug('Exiting camera worker')


class CameraManager(ZmqProcMethod):

    def run(self, zmq_mgr):

        sink = zmq_mgr.bind('XSUB', CAMERA_SINK_ADDR)
        pub = zmq_mgr.bind('XPUB', CAMERA_PUB_ADDR)
        # zmq.proxy(sink, pub)

        poller = zmq_mgr.get_poller(sink, pub)

        while self.keep_running():

            events = dict(poller.poll(0.1))
            if sink in events:
                parts = sink.recv_multipart()
                pub.send_multipart(parts)
            if pub in events:
                # Subscriptions must be passed upstream with xsub/xpub proxy
                parts = pub.recv_multipart()
                sink.send_multipart(parts)

        logger.debug('Exiting camera manager')
