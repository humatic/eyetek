import json
import logging

from .addresses import get_public_events_addr
from .common import ZmqProcMethod
from .event_proxy import subscribe_events
from .events import EVENT_TYPES, bus_to_event


logger = logging.getLogger(__name__)


class PublicEventRelay(ZmqProcMethod):
    """
    Republish the public events of the internal bus as JSON on their own ZMQ
    PUB socket, for native consumers that prefer ZMQ to the WebSocket API.

    Each message has two frames: the event type (e.g. b"position", so that
    subscribers can filter by prefix) and the JSON event.
    """

    def __init__(self, *args, public=False, port=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._public = public
        self._port = port

    def run(self, zmq_mgr):
        filters = sorted(set(EVENT_TYPES.values()))
        bus = subscribe_events(zmq_mgr, filters=filters)
        addr = get_public_events_addr(port=self._port, public=self._public)
        out = zmq_mgr.bind("PUB", addr)
        logger.info("Publishing JSON events at %s", addr)

        while self.keep_running():
            if not bus.poll(200):
                continue
            for msg_type, payload in zmq_mgr.recv_all(bus, max_count=100):
                try:
                    event = bus_to_event(msg_type, payload)
                except Exception:
                    logger.exception("Failed to convert bus message")
                    continue
                if event is not None:
                    out.send_multipart(
                        [event["type"].encode(), json.dumps(event).encode()]
                    )
