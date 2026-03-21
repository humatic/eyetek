import cv2 as cv
import cv2_enumerate_cameras as cv_enum_cams
import hashlib
import json
import logging
import math
import numpy as np
# import rich
import time

from collections import namedtuple
from contextlib import contextmanager
from cv2.videoio_registry import getBackendName

from eyetek.common import (
    ShmCacheServer,
    ShmRotatingBuffer,
    ZmqProcMethod,
    get_now_ms,
    get_platform_info,
    )
from .addresses import CAMERA_SINK_ADDR, CAMERA_PUB_ADDR
from .messages import CAMERA_UID_BYTES, CameraFrameHeader

logger = logging.getLogger(__name__)


# We need an efficient means to share the camera's video stream with other
# processes. This means creating a shared memory buffer for each camera,
# capable of holding up to N image frames at a time for that camera.
# Precomputing a precise size for the buffer based on the camera specs is
# cumbersome, so instead we just create a large buffer and fill it as much
# as possible. Let's aim to support 1-2 seconds worth of 3-channel frames.
# Note that OpenCV's default frame size is 640x480, even if the webcam
# supports higher resolutions.
DEFAULT_CAMERA_BUFFER_SIZE = 100*640*480*3  # bytes


CameraInfo = namedtuple('CameraInfo', [
    'index',          # Camera index for the selected backend
    'name',           # Human-readable device name
    'backend_code',   # OpenCV backend code
    'backend_name',   # OpenCV backend name
    'path',           # Device path (macOS: uniqueID)
    'vid',            # USB Vendor ID (if available)
    'pid',            # USB Product ID (if available)
    'platform_name',  # Human-readable name of underlying system
    'camera_uid',     # Unique, platform-specific identifier for camera
    ])


def _create_uid_hash(**kwargs):
    args = sorted([f'{k}={v or ''}' for k, v in kwargs.items()])
    s = ';'.join(args)
    # logger.debug('_create_uid_hash: %s', s)
    bytes_ = hashlib.sha256(s.encode()).digest()
    return bytes_


def get_camera_uid(cv_cam_info, platform_info):
    """
    Return a hex string that uniquely identifies a specific camera within the
    current application instance. If the camera is USB, this identifier should
    remain consistent regardless of which USB port it's plugged into. However,
    if the camera is utilized by another application instance, then its
    identifier will be different.
    """
    assert isinstance(cv_cam_info, cv_enum_cams.CameraInfo)
    assert isinstance(platform_info, dict)

    # Generate unique 32-byte hash with key values representing the camera
    camera_uid = _create_uid_hash(
        name=cv_cam_info.name,
        backend_name=getBackendName(cv_cam_info.backend),
        vid=cv_cam_info.vid,  # could be None
        pid=cv_cam_info.pid,  # could be None
        instance_uid=platform_info['instance_uid'],
        )

    # Truncate hash and convert to hex string
    camera_uid = camera_uid[:CAMERA_UID_BYTES].hex()
    assert len(camera_uid) == 2*CAMERA_UID_BYTES

    return camera_uid


def list_opencv_cameras(log=False, filter_dups=True):

    debug = logger.debug if log else lambda *args: None
    debug('Scanning for available cameras')

    # Get available platform info
    platform_info = get_platform_info()
    platform_name = platform_info['platform_name']

    # Enumerating by backend results in cleaner indices
    cameras = []
    for i in cv_enum_cams.supported_backends:
        for info in cv_enum_cams.enumerate_cameras(i):
            camera_uid = get_camera_uid(info, platform_info)
            cameras.append(CameraInfo(
                index=info.index,
                name=info.name,
                backend_code=info.backend,
                backend_name=getBackendName(info.backend),
                path=info.path,
                vid=info.vid,
                pid=info.pid,
                platform_name=platform_name,
                camera_uid=camera_uid,
                ))

    # Prefer V4L2 on Linux and MSMF on Windows (move them to beginning)
    preferred = {cv.CAP_V4L2, cv.CAP_MSMF}
    cameras = sorted(cameras, key=lambda x: x.backend_code not in preferred)

    # Log all results
    for info in cameras:
        debug('Available camera: %s', info)

    # Optionally filter out duplicates (leaving preferred backends)
    if filter_dups:
        seen = set()
        def filter_(info):  # noqa: E306

            # TODO: on windows, the MSMF/DSHOW paths are not strict dups, but
            # there it should be possible to remove them. For now just remove
            # the DSHOW cameras.
            if info.backend_code == cv.CAP_DSHOW:
                return False
            if 'Surface Camera Rear' in info.name:
                # TODO: another hack
                return False

            if info.path in seen:
                return False
            else:
                seen.add(info.path)
                return True
        cameras = list(filter(filter_, cameras))

    return cameras


def save_camera_list(path):
    cameras = [info._asdict() for info in list_opencv_cameras()]
    with open(path, 'w') as f:
        json.dump(cameras, f, indent=2)


@contextmanager
def open_camera(index, backend=cv.CAP_ANY):
    cap = cv.VideoCapture(index, backend)
    if not cap.isOpened():
        raise RuntimeError('Cannot open camera')
    try:
        yield cap
    finally:
        # When everything done, release the capture
        cap.release()
        # cv.destroyAllWindows()


class ShmCameraBuffer(ShmRotatingBuffer):

    FRAME_DTYPE = np.uint8

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('size', DEFAULT_CAMERA_BUFFER_SIZE)
        super().__init__(*args, **kwargs)

    def add_frame(self, frame, timestamp):
        data = frame.flatten().data.tobytes()  # numpy array as bytes
        return self.append_data(data, timestamp)

    def _empty_frame(self, shape):
        return np.zeros(shape, dtype=self.FRAME_DTYPE)

    def get_frame(self, i, timestamp, shape, copy=False):

        size = math.prod(shape)
        data = self.get_data(i, size, timestamp)
        if data is None:
            # Return zeros if timestamps don't match
            logger.warning('Timestamp verification failed')
            return self._empty_frame(shape)

        # Wrap shared memory into ndarray
        arr = np.ndarray(shape, dtype=self.FRAME_DTYPE, buffer=data)

        # Optional copy
        arr = arr.copy() if copy else arr

        return arr


class CameraFrameServer(ShmCacheServer):

    SHM_BUFFER_CLASS = ShmCameraBuffer

    def get_frame(self, header, copy=False):

        # Unpack header
        if isinstance(header, bytes):
            header = CameraFrameHeader.unpack(header)
        (camera,
         timestamp,
         shm_name,
         buf_idx,
         rows,
         columns,
         channels) = header

        # Get shared memory object
        shm = self.get_or_connect(shm_name)

        # Retrieve frame from memory
        shape = (rows, columns, channels)
        try:
            frame = shm.get_frame(buf_idx, timestamp, shape, copy=copy)
        except AttributeError:
            frame = shm._empty_frame(shape)

        return frame


class CameraWorker(ZmqProcMethod):

    def __init__(self, *args, cam_info=None, **kwargs):
        super().__init__(*args, **kwargs)
        assert isinstance(cam_info, CameraInfo)
        self.cam_info = cam_info

    def run(self, zmq_mgr):

        socket = zmq_mgr.connect('PUB', CAMERA_SINK_ADDR)

        with ShmCameraBuffer(create=True) as shm:
            logger.debug('Created shared buffer for camera: %s', shm.name)

            # Get shared memory as a Numpy array
            cam_buf = shm.as_ndarray()
            assert cam_buf.ndim == 1 and len(cam_buf) == shm.size
            assert cam_buf.dtype == np.uint8

            cam_idx = self.cam_info.index
            # cam_path = self.cam_info.path
            backend = self.cam_info.backend_code
            camera_uid = self.cam_info.camera_uid
            cam_uid = bytes.fromhex(camera_uid)  # TODO: remove

            logger.debug(
                'Connecting to camera %i (%s) with backend %i (%s) and UID %s',
                cam_idx,
                self.cam_info.name,
                backend,
                self.cam_info.backend_name,
                self.cam_info.camera_uid,
                )
            with open_camera(cam_idx, backend) as cap:

                cap.set(cv.CAP_PROP_FOURCC, cv.VideoWriter_fourcc(*'MJPG'))
                cap.set(cv.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv.CAP_PROP_FRAME_HEIGHT, 480)
                cap.set(cv.CAP_PROP_FPS, 30)  # note: fps may not be respected

                W = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
                H = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
                fps = int(cap.get(cv.CAP_PROP_FPS))  # note: might be wrong
                logger.debug('Camera connected: %ix%i @ %sfps', W, H, fps)

                prev_now = None
                read_attempts = 0
                while self.keep_running():

                    # Capture frame-by-frame
                    ret, frame = cap.read()
                    if not ret:
                        # TODO: reconnect? signal to main process to restart?
                        logging.warning(
                            'Could not grab frames from camera %i.%i',
                            backend, cam_idx)
                        read_attempts += 1
                        if read_attempts >= 3:
                            break
                        else:
                            time.sleep(0.5)
                            continue
                    assert frame.dtype == np.uint8 and frame.ndim == 3
                    assert frame.shape[2] < 256

                    # Get a unique timestamp of the frame in milliseconds.
                    now = get_now_ms()

                    # Skip frame in the unlikely event that it shares the same
                    # timestamp as a previous frame. This can cause problems
                    # downstream.
                    if now == prev_now:
                        logger.warning('Duplicate camera frame timestamp')
                        continue
                    prev_now = now

                    rows, cols, chans = frame.shape
                    try:
                        buf_idx = shm.add_frame(frame, now)
                    except AttributeError:
                        logger.error(
                            'Failed to add camera frame to shared memory')
                        continue

                    # Publish frame header to socket
                    header = CameraFrameHeader(
                        camera=camera_uid,
                        timestamp=now,
                        shm_name=shm.name,
                        buf_idx=buf_idx,
                        rows=rows,
                        columns=cols,
                        channels=chans,
                        ).pack()
                    socket.send_multipart([cam_uid, header])


class CameraManager(ZmqProcMethod):

    def run(self, zmq_mgr):

        sink = zmq_mgr.bind('XSUB', CAMERA_SINK_ADDR)
        pub = zmq_mgr.bind('XPUB', CAMERA_PUB_ADDR)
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
