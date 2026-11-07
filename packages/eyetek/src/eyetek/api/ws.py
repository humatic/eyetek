"""
WebSocket endpoints of the HTTP API: the event stream (server to client)
and data ingest (client to server).
"""

import asyncio
import contextlib
import logging
import warnings

import zmq
import zmq.asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import TypeAdapter, ValidationError

from ..addresses import get_event_pub_addr, get_event_sink_addr
from ..common import get_now_ms
from ..event_proxy import pack_event
from ..events import (
    EVENT_TYPES,
    StreamSampleEvent,
    TargetEventModel,
    bus_to_event,
)
from ..messages import StreamSample, TargetEvent


logger = logging.getLogger(__name__)

# On Windows, zmq.asyncio runs its sockets in a selector thread (via
# tornado), since asyncio's default event loop there can't watch them. It
# warns about that thread every time; the thread is expected.
_PROACTOR_WARNING = "Proactor event loop does not implement add_reader"
warnings.filterwarnings(
    "ignore", message=_PROACTOR_WARNING, category=RuntimeWarning
)


router = APIRouter()


DEFAULT_EVENT_TYPES = ("position", "gesture", "status", "job")


@contextlib.contextmanager
def bus_socket(kind, addr):
    socket = zmq.asyncio.Context.instance().socket(kind)
    socket.setsockopt(zmq.LINGER, 0)
    socket.connect(addr)
    try:
        yield socket
    finally:
        socket.close()


async def _until_disconnect(websocket):
    """Drain incoming messages until the client goes away."""
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
    except (WebSocketDisconnect, RuntimeError):
        return


@router.websocket("/events")
async def events(websocket: WebSocket, types: str | None = None):
    """
    Stream events as JSON messages (see the event schemas). `types` is a
    comma-separated list of event types; default: position, gesture,
    status and job. The current status is sent first when status events
    are asked for, and the current settings when settings events are.
    """
    names = [t.strip() for t in (types or "").split(",") if t.strip()]
    names = set(names or DEFAULT_EVENT_TYPES)
    unknown = names - set(EVENT_TYPES)
    await websocket.accept()
    if unknown:
        await websocket.send_json(
            dict(type="error", detail=f"Unknown event types: {unknown}")
        )
        await websocket.close(code=1003)
        return

    engine = getattr(websocket.app.state, "engine", None)
    with bus_socket(zmq.SUB, get_event_pub_addr()) as socket:
        for msg_type in {EVENT_TYPES[n] for n in names}:
            socket.setsockopt(zmq.SUBSCRIBE, msg_type)
        if engine is not None and "status" in names:
            status = engine.status().model_dump(mode="json")
            await websocket.send_json(dict(type="status", status=status))
        if engine is not None and "settings" in names:
            settings = engine.settings.get().model_dump(mode="json")
            await websocket.send_json(dict(type="settings", settings=settings))

        async def forward():
            while True:
                parts = await socket.recv_multipart()
                event = bus_to_event(*parts[:2])
                if event is not None and event["type"] in names:
                    await websocket.send_json(event)

        await _run_until_disconnect(websocket, forward())


async def _run_until_disconnect(websocket, coro):
    task = asyncio.ensure_future(coro)
    watcher = asyncio.ensure_future(_until_disconnect(websocket))
    try:
        done, _ = await asyncio.wait(
            {task, watcher}, return_when=asyncio.FIRST_COMPLETED
        )
        if task in done:
            task.result()  # re-raise errors
    except (WebSocketDisconnect, RuntimeError):
        pass  # client went away mid-send
    finally:
        for t in (task, watcher):
            t.cancel()
        with contextlib.suppress(Exception):
            await websocket.close()


_IngestMessage = TypeAdapter(TargetEventModel | StreamSampleEvent)


@router.websocket("/ingest")
async def ingest(websocket: WebSocket):
    """
    Send data to Eyetek, one JSON message at a time:

    - {"type": "target", "origin", "coord", "vel"?, "timestamp"?}: an
      on-screen target (pixels), recorded with the camera data
    - {"type": "stream", "name", "values", "timestamp"?}: a sample of an
      external data stream (e.g. a sensor), recorded as stream_<name>.npz

    Timestamps are in ms and default to the time of receipt. Invalid
    messages are answered with {"type": "error", "detail"} and skipped.
    """
    await websocket.accept()
    with bus_socket(zmq.PUB, get_event_sink_addr()) as sink:
        try:
            while True:
                data = await websocket.receive_json()
                try:
                    if isinstance(data, dict):
                        data.setdefault("timestamp", get_now_ms())
                    message = _IngestMessage.validate_python(data)
                    if isinstance(message, TargetEventModel):
                        msg = TargetEvent(
                            message.timestamp,
                            message.origin,
                            message.coord,
                            message.vel,
                        )
                    else:
                        msg = StreamSample(
                            message.name, message.timestamp, message.values
                        )
                except (ValidationError, ValueError) as e:
                    await websocket.send_json(
                        dict(type="error", detail=str(e))
                    )
                    continue
                await sink.send_multipart(pack_event(msg))
        except (WebSocketDisconnect, RuntimeError):
            pass
