import cv2 as cv
import cv2_enumerate_cameras as cv_enum_cams
import json
import logging
import math
import numpy as np
import os
# import rich
import shutil
import time

from collections import namedtuple
from contextlib import contextmanager
from cv2.videoio_registry import getBackendName
from tempfile import TemporaryDirectory

from eyetek.common.multiproc import ZmqProcMethod
from eyetek.common.shared_mem import ShmRotatingBuffer, ShmCacheServer

from .addresses import CAMERA_SINK_ADDR, CAMERA_PUB_ADDR
from .messages import CameraUid, CameraFrameHeader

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
    'index',         # Camera index for the selected backend
    'name',          # Human-readable device name
    'backend_code',  # OpenCV backend code
    'backend_name',  # OpenCV backend name
    'path',          # Device path (macOS: uniqueID)
    'vid',           # USB Vendor ID (if available)
    'pid',           # USB Product ID (if available)
    ])


def list_opencv_cameras(filter_dups=True):

    logger.debug('Scanning for available cameras')

    # Enumerating by backend results in cleaner indices
    cameras = []
    for i in cv_enum_cams.supported_backends:
        for info in cv_enum_cams.enumerate_cameras(i):
            cameras.append(CameraInfo(
                index=info.index,
                name=info.name,
                backend_code=info.backend,
                backend_name=getBackendName(info.backend),
                path=info.path,
                vid=info.vid,
                pid=info.pid,
                ))

    # Prefer V4L2 on Linux and MSMF on Windows (move them to beginning)
    preferred = {cv.CAP_V4L2, cv.CAP_MSMF}
    cameras = sorted(cameras, key=lambda x: x.backend_code not in preferred)

    # Log all results
    for info in cameras:
        logger.debug('Available camera: %s', info)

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
        (shm_id,
         buf_idx,
         timestamp,
         rows,
         columns,
         channels) = header

        # Get shared memory object
        shm = self.get_or_connect(shm_id)

        # Retrieve frame from memory
        shape = (rows, columns, channels)
        try:
            frame = shm.get_frame(buf_idx, timestamp, shape, copy=copy)
        except AttributeError:
            frame = shm._empty_frame(shape)

        return frame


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


def rewrite_video(src_path, writer):
    assert isinstance(src_path, str)
    assert isinstance(writer, cv.VideoWriter)
    cap = cv.VideoCapture(src_path)
    try:
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
            writer.write(frame)
    finally:
        cap.release()


class VideoWriter:

    def __init__(
            self,
            out_path,
            width=None,
            height=None,
            fps=None,
            fourcc=None,
            ):
        self._out_path = out_path
        self._width = width    # can be inferred later
        self._height = height  # can be inferred later
        self._fps = fps or 30  # note: actual FPS may be unknown at write time
        self._fourcc = fourcc or self.infer_fourcc(self._out_path)
        self._writer = None
        self._ts_arr = []

    def __enter__(self):
        # VideoWriter lazy loaded
        return self

    def __exit__(self, *args):
        if self._writer:
            self._writer.release()

    @classmethod
    def infer_fourcc(cls, out_path):
        if out_path.endswith('.avi'):
            fourcc = 'XVID'
        elif out_path.endswith('.mp4'):
            fourcc = 'mp4v'
        elif out_path.endswith('.mkv'):
            # Let's choose to make *.mkv our lossless file format
            fourcc = 'FFV1'
        else:
            raise ValueError('Unabled to infer fourcc string')
        return fourcc

    def _init_writer(self):
        """Return new VideoWriter using class members."""
        return cv.VideoWriter(
            self._out_path,
            cv.VideoWriter_fourcc(*self._fourcc),
            self._fps,
            (self._width, self._height))

    def write(self, frame, header=None):
        if not self._writer:
            self._width = self._width or frame.shape[1]
            self._height = self._height or frame.shape[0]
            self._writer = self._init_writer()
        if header:
            # Track timestamp for FPS estimation
            if isinstance(header, bytes):
                header = CameraFrameHeader.unpack(header)
            self._ts_arr.append(header.timestamp)
            # print('true FPS:', self.estimate_fps())
        self._writer.write(frame)

    @property
    def out_path(self):
        return self._out_path

    @property
    def fps(self):
        return self._fps

    @property
    def num_ts(self):
        return len(self._ts_arr)

    def estimate_fps(self):
        if len(self._ts_arr) < 2:
            raise RuntimeError('Two or more timesteps required')
        # Find mean of time deltas between frames (in ms).
        # Note: Using median instead of mean to remove outliers might seem
        # intuitive, it will also likely cause the total length of the video
        # to be off. This matters when recording simultaneous videos that are
        # intended to line up.
        td = np.mean(np.diff(self._ts_arr))
        return 1000 / td  # frames per second

    def rewrite(self, out_path=None, fps=None, fourcc=None):

        # Close current writer, if any
        if self._writer:
            self._writer.release()
            self._writer = None

        # Resolve new settings (possibly unchanged)
        out_path = out_path or self._out_path
        fps = fps or self._fps
        if not fourcc:
            # Only infer fourcc if file extension has changed
            getext = lambda p: os.path.splitext(p)[1].lower()  # noqa: E731
            if getext(out_path) == getext(self._out_path):
                fourcc = self._fourcc
            else:
                fourcc = self.infer_fourcc(out_path)

        # Apply new settings
        src_path = self._out_path
        self._out_path = out_path
        self._fps = fps
        self._fourcc = fourcc
        logger.debug(
            'New settings: path=%s, fps=%0.2f, fourcc=%s',
            self._out_path, self._fps, self._fourcc)

        # Nothing more to do if there's no file yet
        if not os.path.isfile(src_path):
            return

        with TemporaryDirectory() as tmp_dir:

            # Move current video file to a temp file
            tmp_path = os.path.join(tmp_dir, os.path.basename(src_path))
            shutil.move(src_path, tmp_path)

            # Rewrite old video using new settings
            self._writer = self._init_writer()
            rewrite_video(tmp_path, self._writer)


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
            cam_uid = CameraUid(cam_idx, backend).pack()

            logger.debug(
                'Connecting to camera %i (%s) with backend %i (%s)',
                cam_idx,
                self.cam_info.name,
                backend,
                self.cam_info.backend_name,
                )
            with open_camera(cam_idx, backend) as cap:

                cap.set(cv.CAP_PROP_FOURCC, cv.VideoWriter_fourcc(*'MJPG'))
                cap.set(cv.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv.CAP_PROP_FRAME_HEIGHT, 480)
                cap.set(cv.CAP_PROP_FPS, 30)  # note: fps may not be respected

                W = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
                H = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
                fps = int(cap.get(cv.CAP_PROP_FPS))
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
                    # Note that `time.time` returns the most accurate time
                    # available according to the docs.
                    now = int(time.time() * 1000)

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
                        shm_id=shm.name,
                        buf_idx=buf_idx,
                        timestamp=now,
                        rows=rows,
                        columns=cols,
                        channels=chans,
                        ).pack()
                    socket.send_multipart([cam_uid, header])

        logger.debug('Exiting camera worker')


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
                # Subscriptions must be passed upstream with xsub/xpub proxy
                parts = pub.recv_multipart()
                sink.send_multipart(parts)

        logger.debug('Exiting camera manager')
