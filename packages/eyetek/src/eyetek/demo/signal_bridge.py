# import rich
import multiprocessing as mp

from PySide6.QtCore import QObject, Slot, Signal

from eyetek.common import MultiprocMixin, ZmqProcMethod
from eyetek.server.event_proxy import subscribe_events, unpack_event_message


class SignalBridge(QObject):

    """For relaying ZMQ messages to Qt window."""

    new_event = Signal(bytes, bytes)


class SignalBridgeLoop(ZmqProcMethod):

    def __init__(
            self,
            *args,
            bridge=None,
            subscribe=None,
            **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = bridge
        self._subscribe = subscribe or {}

    def run(self, zmq_mgr):
        socket = subscribe_events(zmq_mgr, **self._subscribe)
        while self.keep_running():
            if socket.poll(200):
                parts = socket.recv_multipart()
                self.bridge.new_event.emit(*parts)


class SignalBridgeMixin(MultiprocMixin):

    def __init__(self, *args, subscribe=None, **kwargs):
        kwargs.setdefault('stop_event', mp.Event())
        super().__init__(*args, **kwargs)
        self._bridge = SignalBridge()
        self._bridge.new_event.connect(self._on_new_event)
        self._subscribe = subscribe

    def start(self, loop_kwargs=None):
        self.start_exit_stack()
        loop_kwargs = loop_kwargs or {}
        loop_kwargs['bridge'] = self._bridge
        loop_kwargs['subscribe'] = self._subscribe
        self.start_thread(SignalBridgeLoop, **loop_kwargs)

    def stop(self):
        self._stop_event.set()
        self.stop_exit_stack()

    @Slot(bytes, bytes)
    def _on_new_event(self, msg_type, msg):
        msg = unpack_event_message(msg_type, msg)
        return self.on_new_event(msg_type, msg)

    def on_new_event(self, msg_type, msg):
        pass
