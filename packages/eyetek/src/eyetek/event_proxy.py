from eyetek.common import ZmqProcMethod, ZmqManager
from . import messages
from .addresses import get_event_sink_addr, get_event_pub_addr


# Event message types
CAMERA_FRAME_EVENT = b"\x01"
FACE_RESULT_EVENT = b"\x02"
POSE_RESULT_EVENT = b"\x03"
RAW_POSITION_EVENT = b"\x04"
RAW_GESTURE_EVENT = b"\x05"
POSITION_EVENT = b"\x06"
GESTURE_EVENT = b"\x07"
TARGET_EVENT = b"\x08"
STREAM_SAMPLE_EVENT = b"\x09"
ENGINE_EVENT = b"\x0a"
RAW_LEAN_EVENT = b"\x0b"
JOYSTICK_EVENT = b"\x0c"


_MSG_TYPE_TO_MSG_CLS = {
    CAMERA_FRAME_EVENT: messages.CameraFrameHeader,
    FACE_RESULT_EVENT: messages.LandmarkResultHeader,
    POSE_RESULT_EVENT: messages.LandmarkResultHeader,
    RAW_POSITION_EVENT: messages.RawPosition,
    RAW_GESTURE_EVENT: messages.RawGesture,
    POSITION_EVENT: messages.FilteredPosition,
    GESTURE_EVENT: messages.DiscreteGesture,
    TARGET_EVENT: messages.TargetEvent,
    STREAM_SAMPLE_EVENT: messages.StreamSample,
    ENGINE_EVENT: messages.EngineEvent,
    RAW_LEAN_EVENT: messages.RawLean,
    JOYSTICK_EVENT: messages.Joystick,
}

_MSG_CLS_TO_MSG_TYPE = {v: k for k, v in _MSG_TYPE_TO_MSG_CLS.items()}


def unpack_event_message(msg_type, msg):
    return _MSG_TYPE_TO_MSG_CLS[msg_type].unpack(msg)


def subscribe_events(
    zmq_mgr,
    socket_addr=None,
    filters=None,
    camera_frame=False,
    face_result=False,
    pose_result=False,
    raw_position=False,
    raw_gesture=False,
    position=False,
    gesture=False,
    target=False,
    stream_sample=False,
    raw_lean=False,
    joystick=False,
):
    if not isinstance(zmq_mgr, ZmqManager):
        raise TypeError("ZmqManager expected")

    filters = filters or []
    if isinstance(filters, bytes):
        filters = [filters]
    if not isinstance(filters, (list, tuple, set)):
        raise TypeError("filters should be an iterable of byte strings")

    filters = set(filters)
    if camera_frame:
        filters.add(CAMERA_FRAME_EVENT)
    if face_result:
        filters.add(FACE_RESULT_EVENT)
    if pose_result:
        filters.add(POSE_RESULT_EVENT)
    if raw_position:
        filters.add(RAW_POSITION_EVENT)
    if raw_gesture:
        filters.add(RAW_GESTURE_EVENT)
    if position:
        filters.add(POSITION_EVENT)
    if gesture:
        filters.add(GESTURE_EVENT)
    if target:
        filters.add(TARGET_EVENT)
    if stream_sample:
        filters.add(STREAM_SAMPLE_EVENT)
    if raw_lean:
        filters.add(RAW_LEAN_EVENT)
    if joystick:
        filters.add(JOYSTICK_EVENT)

    filters = list(filters) or b""  # subscribe all by default
    socket_addr = socket_addr or get_event_pub_addr()
    socket = zmq_mgr.subscribe(socket_addr, filters)

    return socket


def pack_event(msg):
    """The multipart frames (type, payload) of a bus message."""
    return [_MSG_CLS_TO_MSG_TYPE[type(msg)], msg.pack()]


def send_event(sink_socket, msg):
    sink_socket.send_multipart(pack_event(msg))


def send_target_event(sink_socket, **kwargs):
    msg = messages.TargetEvent(**kwargs).pack()
    sink_socket.send_multipart([TARGET_EVENT, msg])


class EventProxy(ZmqProcMethod):
    def __init__(self, *args, public=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._public = public

    def run(self, zmq_mgr):

        sink_addr = get_event_sink_addr(public=self._public)
        pub_addr = get_event_pub_addr(public=self._public)

        sink = zmq_mgr.bind("XSUB", sink_addr)
        pub = zmq_mgr.bind("XPUB", pub_addr)

        poller = zmq_mgr.get_poller(sink, pub)

        while self.keep_running():
            events = dict(poller.poll(200))
            if sink in events:
                parts = sink.recv_multipart()
                pub.send_multipart(parts)
            if pub in events:
                # Subscriptions must be proxied upstream
                parts = pub.recv_multipart()
                sink.send_multipart(parts)
