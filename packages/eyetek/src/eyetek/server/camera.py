import cv2 as cv
import cv2_enumerate_cameras as cv_enum_cams
import logging
import math
import numpy as np
# import rich
import struct
import time
# import zmq

from collections import namedtuple
from contextlib import contextmanager
from cv2.videoio_registry import getBackendName

from eyetek.common.multiproc import ZmqProcMethod
from eyetek.common.shared_mem import ShmBuffer
from eyetek.common.utils import ExitStackServer

from .addresses import CAMERA_SINK_ADDR, CAMERA_PUB_ADDR


logger = logging.getLogger(__name__)


# camera index (1)
# backend index (2)
CAMERA_UID_FORMAT = '<BH'

# timestamp (8)
CAMERA_FRAME_TIMESTAMP_FORMAT = '<Q'

# buffer index (4)
# timestamp (8)
# rows (2)
# columns (2)
# channels (1)
CAMERA_FRAME_HEADER_FORMAT = '<IQHHB'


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


class ShmCameraBuffer(ShmBuffer):

    def __init__(self, **kwargs):
        kwargs.setdefault('size', DEFAULT_CAMERA_BUFFER_SIZE)
        super().__init__(**kwargs)
        self._buf_idx = 0

    def _pack_ts(self, timestamp):
        return struct.pack(CAMERA_FRAME_TIMESTAMP_FORMAT, timestamp)

    def add_frame(self, frame, timestamp):
        assert isinstance(timestamp, int)

        # Get frame and timestamp bytes
        ts = self._pack_ts(timestamp)
        data = frame.flatten().data  # memoryview

        # Check if new data will fit
        size = len(ts) + len(data)
        assert size <= self.size
        if self.size - self._buf_idx < size:
            # Reset the index; not enough space to fit frame and timestamp
            self._buf_idx = 0

        # Flash frame and timestamp bytes to buffer
        i = self._buf_idx
        self.data.buf[i:i+len(ts)] = ts
        self.data.buf[i+len(ts):i+size] = data.tobytes()

        # Update index
        self._buf_idx = i + size

        return i

    def _empty_frame(self, shape):
        return np.zeros(shape, dtype=np.uint8)

    def get_frame(self, i, timestamp, shape, copy=False):
        assert isinstance(timestamp, int)
        dtype = np.uint8

        # Verify that timestamps match
        ts = self._pack_ts(timestamp)
        buf_ts = self.data.buf[i:i+len(ts)]
        if ts != buf_ts:
            # Return zeros if timestamps don't match
            logger.warning('Timestamp verification failed')
            return self._empty_frame(shape)

        # Wrap shared memory into ndarray
        i = i + len(ts)
        size = math.prod(shape)
        buffer = self.data.buf[i:i+size]
        arr = np.ndarray(shape, dtype=dtype, buffer=buffer)

        return arr


class CameraFrameServer(ExitStackServer):

    def __init__(self):
        super().__init__()
        self._shm_cache = {}

    def start(self):
        self.start_exit_stack()

    def stop(self):
        self.stop_exit_stack()

    def has_shm(self, shm_id):
        return shm_id in self._shm_cache

    def get_shm(self, shm_id):
        return self._shm_cache.get(shm_id, None)

    def connect_shm(self, shm_id):

        logger.debug('Camera frame server connecting to shared buffer: %s', shm_id)  # noqa: E501
        shm = self.enter_context(ShmCameraBuffer(create=False, name=shm_id))
        self._shm_cache[shm_id] = shm
        return shm

    def get_frame(self, header):

        # Unpack header
        if isinstance(header, bytes):
            header = unpack_frame_header(header)
        shm_id, buf_idx, now, rows, cols, chans = header

        # Get shared memory object
        shm = self.get_shm(shm_id)
        if shm is None:
            shm = self.connect_shm(shm_id)

        # Retrieve frame from memory
        shape = (rows, cols, chans)
        try:
            frame = shm.get_frame(buf_idx, now, shape)
        except AttributeError:
            frame = shm._empty_frame(shape)

        return frame


def pack_frame_header(shm_id, *args):
    return struct.pack(CAMERA_FRAME_HEADER_FORMAT, *args) + shm_id.encode()


def unpack_frame_header(buf):
    buf, shm_id = buf[:17], buf[17:]
    args = struct.unpack(CAMERA_FRAME_HEADER_FORMAT, buf)
    return (shm_id.decode(), *args)


def pack_camera_uid(cam_idx, backend):
    return struct.pack(CAMERA_UID_FORMAT, cam_idx, backend)


def unpack_camera_uid(buf):
    return struct.unpack(CAMERA_UID_FORMAT, buf)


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


@contextmanager
def open_video_writer(cap, out_path):
    if not out_path.endswith('.avi'):
        out_path += '.avi'
    width = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
    fps = int(cap.get(cv.CAP_PROP_FPS))
    writer = cv.VideoWriter(
        out_path, cv.VideoWriter_fourcc(*'XVID'), fps, (width, height))
    try:
        # Use `writer.write(frame)`
        yield writer
    finally:
        writer.release()


class CameraWorker(ZmqProcMethod):

    def __init__(self, *args, cam_info=None, shm_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        assert isinstance(cam_info, CameraInfo)
        assert isinstance(shm_id, str)
        self.cam_info = cam_info
        self.shm_id = shm_id

    def run(self, zmq_mgr):

        socket = zmq_mgr.connect('PUB', CAMERA_SINK_ADDR)

        logger.debug('Camera worker connecting to shared buffer: %s', self.shm_id)  # noqa: E501
        with ShmCameraBuffer(create=False, name=self.shm_id) as cam_shm:

            # Get shared memory as a Numpy array
            cam_buf = cam_shm.as_ndarray()
            assert cam_buf.ndim == 1 and len(cam_buf) == cam_shm.size
            assert cam_buf.dtype == np.uint8

            cam_idx = self.cam_info.index
            # cam_path = self.cam_info.path
            backend = self.cam_info.backend_code
            cam_uid = pack_camera_uid(cam_idx, backend)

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
                cap.set(cv.CAP_PROP_FPS, 30)

                W = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
                H = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
                fps = int(cap.get(cv.CAP_PROP_FPS))
                logger.debug('Camera connected: %ix%i @ %sfps', W, H, fps)

                prev_now = None
                read_attempts = 0
                while self.keep_running():

                    # Capture frame-by-frame
                    ret, frame = cap.read()
                    now = time.time_ns()  # integer nanoseconds
                    if not ret:
                        # TODO: reconnect? signal to main process to restart?
                        logging.warning(
                            'Could not grab frames from camera %i.%i',
                            backend, cam_idx)
                        read_attempts += 1
                        if read_attempts > 10:
                            break
                        else:
                            time.sleep(0.5)
                            continue
                    assert frame.dtype == np.uint8 and frame.ndim == 3
                    assert frame.shape[2] < 256

                    # Sanity check that timestamps are unique
                    if now == prev_now:
                        logger.warning('Duplicate camera frame timestamp')
                    prev_now = now

                    rows, cols, chans = frame.shape
                    try:
                        buf_idx = cam_shm.add_frame(frame, now)
                    except AttributeError:
                        logger.error(
                            'Failed to add camera frame to shared memory')
                        continue

                    # Publish frame header to socket
                    header = pack_frame_header(
                        self.shm_id, buf_idx, now, rows, cols, chans)
                    socket.send_multipart([cam_uid, header])

        logger.debug('Exiting camera worker')


class CameraManager(ZmqProcMethod):

    def run(self, zmq_mgr):

        sink = zmq_mgr.bind('XSUB', CAMERA_SINK_ADDR)
        pub = zmq_mgr.bind('XPUB', CAMERA_PUB_ADDR)
        # zmq.proxy(sink, pub)

        poller = zmq_mgr.get_poller(sink, pub)

        while self.keep_running():

            events = dict(poller.poll(0.1))
            if sink in events:
                parts = sink.recv_multipart()
                pub.send_multipart(parts)
            if pub in events:
                # Subscriptions must be passed upstream with xsub/xpub proxy
                parts = pub.recv_multipart()
                sink.send_multipart(parts)

        logger.debug('Exiting camera manager')


if __name__ == '__main__':

    cameras = list_opencv_cameras()
    for i, info in enumerate(cameras):
        print(f'{i}:', info)

    import sys, rich
    args = sys.argv[1:]

    if not args:
        sys.exit()

    idx = int(args[0])

    cam = cameras[idx]
    print('Opening', cam)

    t0 = 0
    with open_camera(cam.index, cam.backend_code) as cap:

        # [456528.855002] usb 3-1: Not enough bandwidth for new device state.
        # [456528.855011] usb 3-1: Not enough bandwidth for altsetting 11

        # sudo sh -c 'echo 1000 > /sys/module/usbcore/parameters/usbfs_memory_mb'

        # sudo sh -c 'echo -1 > /sys/module/usbcore/parameters/autosuspend'

        # sudo apt install v4l-utils

        # v4l2-ctl -d /dev/video0 --set-fmt-video=width=640,height=480,pixelformat=MJPG
        # v4l2-ctl -d /dev/video3 --set-fmt-video=width=640,height=480,pixelformat=MJPG
        # v4l2-ctl -d /dev/video5 --set-fmt-video=width=640,height=480,pixelformat=MJPG
        # v4l2-ctl -d /dev/video7 --set-fmt-video=width=640,height=480,pixelformat=MJPG

        # One camera:
        # The pixelformat 'MJPG' is invalid

        cap.set(cv.CAP_PROP_FOURCC, cv.VideoWriter_fourcc(*'MJPG'))
        cap.set(cv.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv.CAP_PROP_FPS, 30)

        # cap.set(cv.CAP_PROP_BUFFERSIZE, 1)

        fourcc = int(cap.get(cv.CAP_PROP_FOURCC))
        print("FOURCC:", "".join([chr((fourcc >> 8*i) & 0xFF) for i in range(4)]))

        while True:
            ret, frame = cap.read()
            t = time.perf_counter()
            if t - t0 > 1:
                t0 = t
                if ret:
                    rich.print(f'{idx}:', '[green]Okay[/green]')
                else:
                    rich.print(f'{idx}:', '[red]Error[/red]')
