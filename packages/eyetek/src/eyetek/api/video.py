"""
Live video of the pipeline's cameras, for watching them in the web app:
JPEG frames, each with the face and pose landmarks found in it.

The camera and landmark workers write frames and results into shared
memory and announce them on the bus; this reads them back, pairs each
frame with its landmarks by timestamp, and sends the newest complete one
at a limited rate, skipping frames when the client falls behind.
"""

import asyncio
import json
import logging
import struct
import time

from collections import deque

import cv2
import zmq

from fastapi import APIRouter, WebSocket

from ..addresses import get_event_pub_addr
from ..camera import ShmCameraBuffer
from ..event_proxy import (
    CAMERA_FRAME_EVENT,
    FACE_RESULT_EVENT,
    POSE_RESULT_EVENT,
)
from ..landmarker import ShmLandmarkBuffer
from ..messages import CameraFrameHeader, LandmarkResultHeader
from .ws import _run_until_disconnect, bus_socket


logger = logging.getLogger(__name__)


router = APIRouter()


LANDMARK_KINDS = ("face", "pose")
FPS_LIMITS = (1, 30)
JPEG_QUALITY = 80

# Frames kept while waiting for their landmarks, which arrive a little later
MAX_PENDING = 15

# Each message: the header's length (4 bytes), the JSON header, the JPEG
HEADER_LENGTH = struct.Struct(">I")


class _Buffers:
    """
    Open shared-memory buffers, the newest one per key. A pipeline restart
    creates new buffers, so older ones are closed rather than kept mapped.
    """

    def __init__(self, buffer_class):
        self._class = buffer_class
        self._open = {}  # key -> buffer

    def get(self, key, name):
        buffer = self._open.get(key)
        if buffer is None or buffer.name != name:
            if buffer is not None:
                buffer.__exit__(None, None, None)
            buffer = self._class(create=False, name=name).__enter__()
            self._open[key] = buffer
        return buffer

    def close(self):
        for buffer in self._open.values():
            buffer.__exit__(None, None, None)
        self._open.clear()


def _points(landmarks):
    """Normalized (x, y) of each landmark, rounded to keep messages small."""
    return [[round(float(x), 4), round(float(y), 4)] for x, y in landmarks]


class VideoStream:
    """One camera's frames, paired with their landmarks by timestamp."""

    def __init__(self, camera, landmarks=()):
        self.camera = camera
        self.landmarks = tuple(landmarks)
        self._frames = deque(maxlen=MAX_PENDING)  # (timestamp, frame)
        self._results = {kind: {} for kind in self.landmarks}  # ts -> pts
        self._cameras = _Buffers(ShmCameraBuffer)
        self._landmark_buffers = _Buffers(ShmLandmarkBuffer)

    def close(self):
        self._cameras.close()
        self._landmark_buffers.close()

    def add(self, msg_type, payload):
        """Take in a bus message (others' cameras are ignored)."""
        if msg_type == CAMERA_FRAME_EVENT:
            header = CameraFrameHeader.unpack(payload)
            if header.camera == self.camera:
                self._add_frame(header)
        elif msg_type in (FACE_RESULT_EVENT, POSE_RESULT_EVENT):
            header = LandmarkResultHeader.unpack(payload)
            if header.camera == self.camera:
                self._add_result(header)

    def _add_frame(self, header):
        buffer = self._cameras.get(header.camera, header.shm_name)
        shape = (header.rows, header.columns, header.channels)
        # Copied now: the camera soon overwrites its slot in the buffer
        frame = buffer.get_frame(
            header.buf_idx, header.timestamp, shape, copy=True
        )
        self._frames.append((header.timestamp, frame))

    def _add_result(self, header):
        kind = "face" if header.is_face_result else "pose"
        if kind not in self._results:
            return
        buffer = self._landmark_buffers.get("landmarks", header.shm_name)
        result = buffer.get_result(header, copy=True)
        points = None if result is None else _points(result[0][:, :2])
        results = self._results[kind]
        results[header.timestamp] = points
        while len(results) > MAX_PENDING:
            results.pop(next(iter(results)))

    def latest(self):
        """
        The newest frame whose requested landmarks have all arrived, as
        (timestamp, frame, {kind: points or None}), or None. Older frames
        are dropped. When many frames wait (e.g. pose landmarking is off),
        the newest goes out with whatever landmarks it has.
        """
        for i in range(len(self._frames) - 1, -1, -1):
            timestamp, _ = self._frames[i]
            if all(timestamp in r for r in self._results.values()):
                return self._take(i)
        if len(self._frames) == MAX_PENDING:
            return self._take(len(self._frames) - 1)
        return None

    def _take(self, i):
        timestamp, frame = self._frames[i]
        found = {k: r.get(timestamp) for k, r in self._results.items()}
        for _ in range(i + 1):
            self._frames.popleft()
        return timestamp, frame, found


def encode_message(camera, timestamp, frame, landmarks):
    """A frame and its landmarks as one binary WebSocket message."""
    ok, jpeg = cv2.imencode(
        ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]
    )
    if not ok:
        raise ValueError("Failed to encode a frame")
    height, width = frame.shape[:2]
    header = json.dumps(
        dict(
            camera=camera,
            timestamp=timestamp,
            width=width,
            height=height,
            **landmarks,
        ),
        separators=(",", ":"),
    ).encode()
    return HEADER_LENGTH.pack(len(header)) + header + jpeg.tobytes()


@router.websocket("/video")
async def video(
    websocket: WebSocket,
    camera: str,
    landmarks: str | None = None,
    fps: float = 15,
):
    """
    Stream a camera's video while tracking runs. `camera` is a camera UID
    of the running pipeline; `landmarks` is a comma-separated list of
    "face" and "pose" to send with each frame; `fps` limits the rate.

    Each binary message is a 4-byte big-endian length, a JSON header of
    that length ({camera, timestamp, width, height}, plus "face" and "pose"
    as lists of normalized [x, y] points, or null where none were found),
    then the frame as JPEG.
    """
    kinds = [k.strip() for k in (landmarks or "").split(",") if k.strip()]
    unknown = set(kinds) - set(LANDMARK_KINDS)
    await websocket.accept()
    if unknown:
        await websocket.send_json(
            dict(type="error", detail=f"Unknown landmarks: {unknown}")
        )
        await websocket.close(code=1003)
        return
    interval = 1 / min(max(fps, FPS_LIMITS[0]), FPS_LIMITS[1])

    stream = VideoStream(camera, kinds)
    with bus_socket(zmq.SUB, get_event_pub_addr()) as socket:
        socket.setsockopt(zmq.SUBSCRIBE, CAMERA_FRAME_EVENT)
        if "face" in kinds:
            socket.setsockopt(zmq.SUBSCRIBE, FACE_RESULT_EVENT)
        if "pose" in kinds:
            socket.setsockopt(zmq.SUBSCRIBE, POSE_RESULT_EVENT)

        async def forward():
            sent = 0
            while True:
                if await socket.poll(50):
                    while await socket.poll(0):
                        parts = await socket.recv_multipart()
                        stream.add(*parts[:2])
                now = time.monotonic()
                if now - sent < interval:
                    continue
                item = stream.latest()
                if item is None:
                    continue
                message = await asyncio.to_thread(
                    encode_message, camera, *item
                )
                await websocket.send_bytes(message)
                sent = now

        try:
            await _run_until_disconnect(websocket, forward())
        finally:
            stream.close()
