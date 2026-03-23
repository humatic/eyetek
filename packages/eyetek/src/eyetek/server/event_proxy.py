
from eyetek.common import ZmqProcMethod, ZmqManager
from . import messages
from .addresses import EVENT_SINK_ADDR, EVENT_PUB_ADDR


# Event message types
CAMERA_FRAME_EVENT = b'\x01'
FACE_RESULT_EVENT = b'\x02'
POSE_RESULT_EVENT = b'\x03'
RAW_POSITION_EVENT = b'\x04'
RAW_GESTURE_EVENT = b'\x05'
POSITION_EVENT = b'\x06'
GESTURE_EVENT = b'\x07'
DWELL_EVENT = b'\x08'


_MSG_TYPE_TO_MSG_CLS = {
    CAMERA_FRAME_EVENT: messages.CameraFrameHeader,
    FACE_RESULT_EVENT: messages.LandmarkResultHeader,
    POSE_RESULT_EVENT: messages.LandmarkResultHeader,
    RAW_POSITION_EVENT: messages.RawPosition,
    RAW_GESTURE_EVENT: messages.RawGesture,
    POSITION_EVENT: messages.FilteredPosition,
    GESTURE_EVENT: messages.FilteredGesture,
    DWELL_EVENT: messages.DwellEvent,
    }


def unpack_event_message(msg_type, msg):
    return _MSG_TYPE_TO_MSG_CLS[msg_type].unpack(msg)


def subscribe_events(
    zmq_mgr,
    camera_frame=False,
    face_result=False,
    pose_result=False,
    raw_position=False,
    raw_gesture=False,
    position=False,
    gesture=False,
    dwell=False,
):
    if not isinstance(zmq_mgr, ZmqManager):
        raise TypeError('ZmqManager expected')

    filters = []
    if camera_frame:
        filters.append(CAMERA_FRAME_EVENT)
    if face_result:
        filters.append(FACE_RESULT_EVENT)
    if pose_result:
        filters.append(POSE_RESULT_EVENT)
    if raw_position:
        filters.append(RAW_POSITION_EVENT)
    if raw_gesture:
        filters.append(RAW_GESTURE_EVENT)
    if position:
        filters.append(POSITION_EVENT)
    if gesture:
        filters.append(GESTURE_EVENT)
    if dwell:
        filters.append(DWELL_EVENT)

    filters = filters or b''  # subscribe all by default
    return zmq_mgr.subscribe(EVENT_PUB_ADDR, filters)


class EventProxy(ZmqProcMethod):

    def run(self, zmq_mgr):

        sink = zmq_mgr.bind('XSUB', EVENT_SINK_ADDR)
        pub = zmq_mgr.bind('XPUB', EVENT_PUB_ADDR)
        # zmq.proxy(sink, pub)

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
