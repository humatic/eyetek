# Eyetek client

Lightweight Python client for the [Eyetek](https://github.com/humatic/eyetek)
server's HTTP and WebSocket API. It doesn't need PyTorch, MediaPipe or OpenCV,
so it suits applications that only consume Eyetek's events, on the same
machine or another one.

    pip install eyetek-client

```python
from eyetek_client import Eyetek

with Eyetek() as eyetek:  # http://127.0.0.1:8080 by default
    eyetek.start()  # the pipeline described by the server's settings
    for event in eyetek.events(["position", "gesture"]):
        print(event)
```

An asyncio version is available as `AsyncEyetek`.
