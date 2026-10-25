import av
import cv2 as cv
import logging
import numpy as np
import os

from fractions import Fraction

from .messages import CameraFrameHeader


logger = logging.getLogger(__name__)


# Frame timestamps are in milliseconds
TIME_BASE = Fraction(1, 1000)

# Codec per file extension. MPEG-4 Part 2 matches the "mp4v" fourcc that
# OpenCV used previously; FFV1 in *.mkv is our lossless format.
CODECS = {
    ".mp4": "mpeg4",
    ".avi": "mpeg4",
    ".mkv": "ffv1",
}

# Constant-quality settings per codec (encoder options for libavcodec).
# A quantizer cap keeps quality independent of the frame rate; qmax=4 gives
# roughly the size and quality of OpenCV's mp4v output.
CODEC_OPTIONS = {
    "mpeg4": {"qmin": "2", "qmax": "4"},
}

PIXEL_FORMATS = {
    "mpeg4": "yuv420p",
    "ffv1": "bgr0",
}


def infer_codec(out_path):
    ext = os.path.splitext(out_path)[1].lower()
    try:
        return CODECS[ext]
    except KeyError:
        raise ValueError(f"Unable to infer video codec for {out_path!r}")


def count_frames(src_path):
    i = 0
    cap = cv.VideoCapture(src_path)
    try:
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
            i += 1
    finally:
        cap.release()
    return i


class StreamingVideoWriter:
    """
    Stream camera frames to a video file as they arrive.

    Each frame is stamped with its capture time rather than an assumed frame
    rate, so the file plays back with the camera's true (and possibly
    variable) timing. This matters because OpenCV can't report a camera's
    real FPS reliably. FFmpeg comes bundled with PyAV, so no system install
    is needed.
    """

    def __init__(self, out_path, codec=None):
        self._out_path = os.fspath(out_path)
        self._codec = codec or infer_codec(self._out_path)
        self._container = None
        self._stream = None
        self._ts_arr = []

    @property
    def out_path(self):
        return self._out_path

    def __enter__(self):
        # Container is opened lazily, once the frame size is known
        return self

    def __exit__(self, *args):
        self.close()

    def _open(self, width, height):
        container = av.open(self._out_path, mode="w")
        try:
            stream = container.add_stream(self._codec)
            stream.width = width
            stream.height = height
            stream.pix_fmt = PIXEL_FORMATS.get(self._codec, "yuv420p")
            stream.time_base = TIME_BASE
            stream.codec_context.time_base = TIME_BASE
            stream.codec_context.options = CODEC_OPTIONS.get(self._codec, {})
        except Exception:
            container.close()
            raise
        self._container = container
        self._stream = stream

    def _mux(self, frame):
        for packet in self._stream.encode(frame):
            self._container.mux(packet)

    def write(self, frame, header):
        if isinstance(header, bytes):
            header = CameraFrameHeader.unpack(header)
        timestamp = header.timestamp

        # Timestamps must strictly increase
        if self._ts_arr and timestamp <= self._ts_arr[-1]:
            logger.warning("Dropping out-of-order video frame")
            return

        if self._container is None:
            self._open(width=frame.shape[1], height=frame.shape[0])

        fmt = "bgr24" if frame.ndim == 3 else "gray"
        video_frame = av.VideoFrame.from_ndarray(frame, format=fmt)
        video_frame.pts = timestamp - (self._ts_arr or [timestamp])[0]
        video_frame.time_base = TIME_BASE
        self._mux(video_frame)
        self._ts_arr.append(timestamp)

    def close(self):
        if self._container is None:
            return
        try:
            self._mux(None)  # flush the encoder
        finally:
            self._container.close()
            self._container = None
            self._stream = None

    def estimate_fps(self):
        if len(self._ts_arr) < 2:
            raise RuntimeError("Two or more timesteps required")
        # Find median of time deltas between frames (in ms)
        td = np.median(np.diff(self._ts_arr))
        return 1000 / td  # frames per second
