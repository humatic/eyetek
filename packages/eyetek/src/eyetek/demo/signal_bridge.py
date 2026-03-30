# import rich

from PySide6.QtCore import Qt, QObject, Slot, Signal

from eyetek.common import MultiprocMixin, ZmqProcMethod, ZmqManager
from eyetek.server.addresses import get_event_sink_addr
from eyetek.server.event_proxy import (
    subscribe_events, unpack_event_message, send_target_event)


class SignalBridge(QObject):

    """For relaying ZMQ messages to Qt window."""

    # Events originating from event publisher socket
    new_event = Signal(bytes, bytes)

    # Signals to call server manager commands. Note that any output objects
    # should be lists to which the server output can be appended. In this case
    # an object type is utilized in the signal definition rather than a list
    # because it appears that lists are copied by Qt; whereas objects are
    # simply passed by reference.
    start_stream = Signal(dict, object)
    stop_stream = Signal(dict, object)
    start_record = Signal(dict, object)
    stop_record = Signal(dict, object)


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


class SignalBridgeMixin(MultiprocMixin):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = SignalBridge()
        self.bridge.new_event.connect(self._on_new_event)

        # Connect server signals using QueuedConnection to prevent UI hanging
        self.bridge.start_stream.connect(self._on_start_stream, Qt.QueuedConnection)  # noqa: E501
        self.bridge.stop_stream.connect(self._on_stop_stream, Qt.QueuedConnection)  # noqa: E501
        self.bridge.start_record.connect(self._on_start_record, Qt.QueuedConnection)  # noqa: E501
        self.bridge.stop_record.connect(self._on_stop_record, Qt.QueuedConnection)  # noqa: E501

        # ZMQ sockets
        self._zmq_mgr = None
        self._event_sink = None

    @Slot(dict, object)
    def _on_start_stream(self, kwargs, output):
        server_mgr = self.get_server_manager()
        server_mgr.start_stream(**kwargs)
        self.add_finalizer(server_mgr.cleanup)

    @Slot(dict, object)
    def _on_stop_stream(self, kwargs, output):
        server_mgr = self.get_server_manager()
        server_mgr.stop_stream(**kwargs)

    @Slot(dict, object)
    def _on_start_record(self, kwargs, output):
        server_mgr = self.get_server_manager()
        out_path = server_mgr.start_record(**kwargs)
        if isinstance(output, list):
            output.append(out_path)

    @Slot(dict, object)
    def _on_stop_record(self, kwargs, output):
        server_mgr = self.get_server_manager()
        server_mgr.stop_record()

    @Slot(bytes, bytes)
    def _on_new_event(self, msg_type, msg):
        msg = unpack_event_message(msg_type, msg)
        return self.on_new_event(msg_type, msg)

    def on_new_event(self, msg_type, msg):
        pass

    def get_server_manager(self):
        raise NotImplementedError

    def connect_event_sink(self):

        # Open socket to events stream so we can publish target data.
        # The socket and ZMQ context will be cleaned up when app stops.
        if not self._zmq_mgr:
            self._zmq_mgr = self.enter_context(ZmqManager())
        if not self._event_sink:
            addr = get_event_sink_addr()
            self._event_sink = self._zmq_mgr.connect('PUB', addr)

    def send_target_event(self, origin=None, coord=None, vel=None):
        origin = (0, 0) if origin is None else origin
        coord = (0, 0) if coord is None else coord
        vel = (0, 0) if vel is None else vel
        send_target_event(
            self._event_sink, origin=origin, coord=coord, vel=vel)
