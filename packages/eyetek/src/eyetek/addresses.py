import os


# Note: these were previously 81110-81113, which exceed the maximum TCP port
# (65535). libzmq silently truncated them to 16 bits, so the ports actually
# bound were 15574-15577. Keep those values so existing setups still match.
SINGLETON_PORT = 15574
EVENT_SINK_PORT = 15575
EVENT_PUB_PORT = 15576
VIDEO_BROADCAST_PORT = 15577

# Public event stream: the JSON events of events.py, for native consumers
# that prefer ZMQ over the API's WebSocket
PUBLIC_EVENTS_PORT = 15578

WEB_API_PORT = 8080

# Environment variable that moves the whole block of ZMQ ports, keeping their
# offsets (e.g. to run a second Eyetek, or tests next to a running one).
# Worker processes inherit it.
PORT_BASE_ENV_VAR = "EYETEK_PORT_BASE"

_DEFAULT_PORTS = dict(
    singleton=SINGLETON_PORT,
    event_sink=EVENT_SINK_PORT,
    event_pub=EVENT_PUB_PORT,
    video=VIDEO_BROADCAST_PORT,
    public_events=PUBLIC_EVENTS_PORT,
)


def get_port(name):
    """A ZMQ port by name, honoring EYETEK_PORT_BASE."""
    port = _DEFAULT_PORTS[name]
    base = os.getenv(PORT_BASE_ENV_VAR)
    if base:
        port = int(base) + port - SINGLETON_PORT
    return port


def get_zmq_addr(port, public=False, transport="tcp"):
    if public:
        return f"{transport}://*:{port}"
    else:
        return f"{transport}://127.0.0.1:{port}"


def get_event_sink_addr(port=None, public=False):
    return get_zmq_addr(port or get_port("event_sink"), public=public)


def get_event_pub_addr(port=None, public=False):
    return get_zmq_addr(port or get_port("event_pub"), public=public)


def get_public_events_addr(port=None, public=False):
    return get_zmq_addr(port or get_port("public_events"), public=public)


def get_video_broadcast_addr(port=None, public=False):
    return get_zmq_addr(port or get_port("video"), public=public)


def get_web_api_addr(port=None, public=False):
    port = port or WEB_API_PORT
    if public:
        return f"0.0.0.0:{port}"
    else:
        return f"127.0.0.1:{port}"


def validate_video_broadcast_addr(addr):
    addr = addr.strip()
    try:
        # See if last part after colon (if any) is an int
        int(addr.rsplit(":")[-1])
    except ValueError:
        addr += f":{get_port('video')}"
    if "://" not in addr:
        addr = "tcp://" + addr
    return addr
