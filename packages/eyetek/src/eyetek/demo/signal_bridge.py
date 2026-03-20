import rich
import multiprocessing as mp

from PySide6.QtCore import QObject, Slot, Signal

from eyetek.common import MultiprocMixin, ZmqProcMethod
from eyetek.server.addresses import (
    CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR, INFERENCE_PUB_ADDR)
from eyetek.server.inference import unpack_inference_message


class SignalBridge(QObject):

    """For relaying ZMQ messages to Qt window."""

    camera_ready = Signal(bytes, bytes)
    landmark_ready = Signal(bytes, bytes)
    inference_ready = Signal(bytes, bytes)


class SignalBridgeLoop(ZmqProcMethod):

    def __init__(
            self,
            *args,
            bridge=None,
            inference=True,
            camera=False,
            landmark=False,
            **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = bridge
        self._inference = inference
        self._camera = camera
        self._landmark = landmark

    def run(self, zmq_mgr):

        signals = {}

        if self._camera:
            socket = zmq_mgr.subscribe(CAMERA_PUB_ADDR)
            signals[socket] = self.bridge.camera_ready

        if self._landmark:
            socket = zmq_mgr.subscribe(LANDMARK_PUB_ADDR)
            signals[socket] = self.bridge.landmark_ready

        if self._inference:
            socket = zmq_mgr.subscribe(INFERENCE_PUB_ADDR)
            signals[socket] = self.bridge.inference_ready

        if not signals:
            return

        poller = zmq_mgr.get_poller(*signals.keys())

        while self.keep_running():

            events = dict(poller.poll(200))

            for socket in events.keys():
                parts = socket.recv_multipart()
                signals[socket].emit(*parts)


class SignalBridgeMixin(MultiprocMixin):

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('stop_event', mp.Event())
        super().__init__(*args, **kwargs)
        self._bridge = SignalBridge()
        self._bridge.camera_ready.connect(self._on_camera_ready)
        self._bridge.landmark_ready.connect(self._on_landmark_ready)
        self._bridge.inference_ready.connect(self._on_inference_ready)

    def start(self, loop_kwargs=None):
        self.start_exit_stack()
        loop_kwargs = loop_kwargs or {}
        loop_kwargs['bridge'] = self._bridge
        self.start_thread(SignalBridgeLoop, **loop_kwargs)

    def stop(self):
        self._stop_event.set()
        self.stop_exit_stack()

    @Slot(bytes, bytes)
    def _on_camera_ready(self, *args):
        return self.on_camera_ready(*args)

    @Slot(bytes, bytes)
    def _on_landmark_ready(self, *args):
        return self.on_landmark_ready(*args)

    @Slot(bytes, bytes)
    def _on_inference_ready(self, msg_type, msg):
        msg = unpack_inference_message(msg_type, msg)
        return self.on_inference_ready(msg)

    def on_camera_ready(self, *args):
        pass

    def on_landmark_ready(self, *args):
        pass

    def on_inference_ready(self, msg):
        pass
