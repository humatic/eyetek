import rich  # noqa: F401

from PySide6.QtCore import Qt, QObject, Slot, Signal

from eyetek.common import ZmqProcMethod, ZmqManager, get_now_ms
from eyetek.server.addresses import get_event_sink_addr
from eyetek.server.event_proxy import (
    subscribe_events, unpack_event_message, send_target_event)
from eyetek.server.server import ServerManager
from eyetek.server.video_broadcast import decompress_frame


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
    start_calibrate = Signal(dict, object)
    stop_calibrate = Signal(dict, object)

    # Compressed video frames
    video_broadcast = Signal(bytes, bytes)


class SignalBridgeLoop(ZmqProcMethod):

    def __init__(
            self,
            *args,
            bridge=None,
            subscribe=None,
            video_addr=None,
            **kwargs):
        super().__init__(*args, **kwargs)
        if not bridge:
            raise ValueError('SignalBridge required')
        self.bridge = bridge
        self._subscribe = subscribe or {}

        # Remote video stream addresses
        video_addr = video_addr or []
        if isinstance(video_addr, str):
            video_addr = [video_addr]
        self._video_addresses = video_addr

    def run(self, zmq_mgr):

        event_sock = subscribe_events(zmq_mgr, **self._subscribe)
        video_socks = {
            zmq_mgr.subscribe(addr) for addr in self._video_addresses}

        poller = zmq_mgr.get_poller(event_sock, *video_socks)

        while self.keep_running():

            events = dict(poller.poll(200))

            # Emit signal for each event message
            if event_sock in events:
                parts = event_sock.recv_multipart()
                self.bridge.new_event.emit(*parts)

            # Emit signals for each remote video stream
            for sock in (events.keys() & video_socks):
                parts = sock.recv_multipart()
                self.bridge.video_broadcast.emit(*parts)


class SignalBridgeMixin:

    def __init__(
            self,
            zmq_mgr,
            server_mgr,
            *args,
            bridge=None,
            **kwargs,
            ):

        if not isinstance(zmq_mgr, ZmqManager):
            raise ValueError('ZmqManager required')
        if not isinstance(server_mgr, ServerManager):
            raise ValueError('ServerManager required')

        super().__init__(*args, **kwargs)

        self.bridge = bridge or SignalBridge()
        self.bridge.new_event.connect(self._on_new_event)
        self.bridge.video_broadcast.connect(self._on_video_broadcast)

        # Connect server signals using QueuedConnection to prevent UI hanging
        self.bridge.start_stream.connect(self._on_start_stream, Qt.QueuedConnection)  # noqa: E501
        self.bridge.stop_stream.connect(self._on_stop_stream, Qt.QueuedConnection)  # noqa: E501
        self.bridge.start_record.connect(self._on_start_record, Qt.QueuedConnection)  # noqa: E501
        self.bridge.stop_record.connect(self._on_stop_record, Qt.QueuedConnection)  # noqa: E501
        self.bridge.start_calibrate.connect(self._on_start_calibrate, Qt.QueuedConnection)  # noqa: E501
        self.bridge.stop_calibrate.connect(self._on_stop_calibrate, Qt.QueuedConnection)  # noqa: E501

        # Open socket to events stream so we can publish target data.
        # The socket will be cleaned up when the ZMQ manager exits.
        self._zmq_mgr = zmq_mgr
        self._event_sink = zmq_mgr.connect('PUB', get_event_sink_addr())

        # Reference to started ServerManager
        self._server_mgr = server_mgr

    @property
    def server_mgr(self):
        return self._server_mgr

    @Slot(dict, object)
    def _on_start_stream(self, kwargs, output):
        self._server_mgr.start_stream(**kwargs)
        # self.add_finalizer(server_mgr.cleanup)

    @Slot(dict, object)
    def _on_stop_stream(self, kwargs, output):
        self._server_mgr.stop_stream(**kwargs)

    @Slot(dict, object)
    def _on_start_record(self, kwargs, output):
        out_path = self._server_mgr.start_record(**kwargs)
        if isinstance(output, list):
            output.append(out_path)

    @Slot(dict, object)
    def _on_stop_record(self, kwargs, output):
        self._server_mgr.stop_record()

    @Slot(dict, object)
    def _on_start_calibrate(self, kwargs, output):
        self._server_mgr.start_calibrate(**kwargs)

    @Slot(dict, object)
    def _on_stop_calibrate(self, kwargs, output):
        self._server_mgr.stop_calibrate()

    @Slot(bytes, bytes)
    def _on_new_event(self, msg_type, msg):
        msg = unpack_event_message(msg_type, msg)
        return self.on_new_event(msg_type, msg)

    def on_new_event(self, msg_type, msg):
        pass

    @Slot(bytes, bytes)
    def _on_video_broadcast(self, cam_uid, buf):
        cam_uid = cam_uid.decode()
        frame = decompress_frame(buf)
        return self.on_video_broadcast(cam_uid, frame)

    def on_video_broadcast(self, cam_uid, frame):
        pass

    def send_target_event(
            self, timestamp=None, origin=None, coord=None, vel=None):
        timestamp = get_now_ms() if timestamp is None else timestamp
        origin = (0, 0) if origin is None else origin
        coord = (0, 0) if coord is None else coord
        vel = (0, 0) if vel is None else vel
        send_target_event(
            self._event_sink,
            timestamp=timestamp,
            origin=origin,
            coord=coord,
            vel=vel)
