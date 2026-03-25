SINGLETON_PORT = 81110
EVENT_SINK_PORT = 81111
EVENT_PUB_PORT = 81112

WEB_API_PORT = 8080


def get_tcp_addr(port, public=False):
    if public:
        return f'tcp://0.0.0.0:{port}'
    else:
        return f'tcp://127.0.0.1:{port}'


def get_event_sink_addr(port=None, public=False):
    return get_tcp_addr(port or EVENT_SINK_PORT, public=public)


def get_event_pub_addr(port=None, public=False):
    return get_tcp_addr(port or EVENT_PUB_PORT, public=public)


def get_web_api_addr(port=None, public=False):
    port = port or WEB_API_PORT
    if public:
        return f'0.0.0.0:{port}'
    else:
        return f'127.0.0.1:{port}'
