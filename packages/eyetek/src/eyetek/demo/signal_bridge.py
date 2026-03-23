# import rich

from PySide6.QtCore import QObject, Slot, Signal

from eyetek.common import ZmqProcMethod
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
        if not bridge:
            raise ValueError('SignalBridge object required')
        self.bridge = bridge
        self._subscribe = subscribe or {}

    def run(self, zmq_mgr):
        socket = subscribe_events(zmq_mgr, **self._subscribe)
        while self.keep_running():
            if socket.poll(200):
                parts = socket.recv_multipart()
                self.bridge.new_event.emit(*parts)


class SignalBridgeMixin:

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = SignalBridge()
        self.bridge.new_event.connect(self._on_new_event)

    @Slot(bytes, bytes)
    def _on_new_event(self, msg_type, msg):
        msg = unpack_event_message(msg_type, msg)
        return self.on_new_event(msg_type, msg)

    def on_new_event(self, msg_type, msg):
        pass
