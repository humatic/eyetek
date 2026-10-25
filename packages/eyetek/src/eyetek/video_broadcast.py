import cv2 as cv
import numpy as np

from eyetek.common import ZmqProcMethod
from .addresses import get_video_broadcast_addr
from .camera import CameraFrameServer
from .event_proxy import subscribe_events, unpack_event_message


def compress_frame(frame: np.ndarray, quality: int = 70) -> bytes:
    """
    Converts an RGB frame (H, W, 3) to grayscale and compresses it to
    JPEG bytes of variable quality.

    Args:
        frame_rgb: Numpy array of shape (480, 640, 3) with dtype uint8.
        quality: JPEG quality (0-100). Lower = smaller size, more artifacts.

    Returns:
        Compressed JPEG byte string.
    """

    # Convert RGB to Grayscale
    if frame.ndim == 3 and frame.shape[2] == 3:
        frame = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)

    # Encode to JPEG
    encode_param = [int(cv.IMWRITE_JPEG_QUALITY), quality]
    success, encoded = cv.imencode('.jpg', frame, encode_param)

    if not success:
        raise ValueError('Failed to encode frame')

    return encoded


def decompress_frame(buf):
    encoded = np.frombuffer(buf, np.uint8)
    frame = cv.imdecode(encoded, cv.IMREAD_GRAYSCALE)
    return frame


class VideoBroadcast(ZmqProcMethod):

    def __init__(self, *args, public=False, quality=20, **kwargs):
        super().__init__(*args, **kwargs)
        self._public = public
        self._quality = quality

    def run(self, zmq_mgr):

        with self.new_exit_stack():

            addr = get_video_broadcast_addr(public=self._public)
            video_sock = zmq_mgr.bind('PUB', addr)
            event_sock = subscribe_events(zmq_mgr, camera_frame=True)
            frame_server = self.enter_context(CameraFrameServer())

            ready_triggered = False
            while self.keep_running():

                if not event_sock.poll(200):
                    continue

                # Signal "ready" as soon as first message comes in
                if not ready_triggered:
                    self.trigger_ready_event(strict=False)
                    ready_triggered = True

                # Receive entire backlog of available camera messages.
                # We only want to send the most recent frame per camera.
                latest = {}
                for msg_type, msg in zmq_mgr.recv_all(event_sock):

                    # Decode and track latest CameraFrameHeader per camera
                    msg = unpack_event_message(msg_type, msg)
                    latest[msg.camera] = msg

                # Send latest frame for each camera in the set
                for camera, msg in latest.items():

                    # Retrieve camera frame data
                    frame = frame_server.get_frame(msg, copy=False)

                    # Compress frame as grayscale JPEG
                    compressed = compress_frame(frame, quality=self._quality)
                    # print('%0.4f' % (compressed.size / frame.size))

                    # Send frame bytes over socket
                    cam_uid = msg.camera.encode()
                    video_sock.send_multipart([cam_uid, compressed.tobytes()])
