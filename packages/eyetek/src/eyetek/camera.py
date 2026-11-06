import cv2 as cv
import cv2_enumerate_cameras as cv_enum_cams
import hashlib
import json
import logging
import math
import numpy as np
import os
import re
import sys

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
from .addresses import get_event_sink_addr
from .event_proxy import CAMERA_FRAME_EVENT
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
DEFAULT_CAMERA_BUFFER_SIZE = 100 * 640 * 480 * 3  # bytes


CameraInfo = namedtuple(
    "CameraInfo",
    [
        "index",  # Camera index for the selected backend
        "name",  # Human-readable device name
        "backend_code",  # OpenCV backend code
        "backend_name",  # OpenCV backend name
        "path",  # Device path (macOS: uniqueID)
        "vid",  # USB Vendor ID (if available)
        "pid",  # USB Product ID (if available)
        "platform_name",  # Human-readable name of underlying system
        "camera_uid",  # Unique, platform-specific identifier for camera
    ],
)


def _create_uid_hash(**kwargs):
    args = sorted([f"{k}={v or ''}" for k, v in kwargs.items()])
    s = ";".join(args)
    # logger.debug('_create_uid_hash: %s', s)
    bytes_ = hashlib.sha256(s.encode()).digest()
    return bytes_


def create_camera_uid(**kwargs):

    # Generate unique 32-byte hash from kwargs
    camera_uid = _create_uid_hash(**kwargs)

    # Truncate hash and convert to hex string
    camera_uid = camera_uid[:CAMERA_UID_BYTES].hex()
    assert len(camera_uid) == 2 * CAMERA_UID_BYTES

    return camera_uid


# Where Linux describes its devices (a module setting, for tests)
SYSFS = "/sys"

# A Linux video device node
_VIDEO_NODE_RE = re.compile(r"^/dev/(video\d+)$")
# A USB interface's sysfs name: bus-ports:config.interface (e.g. 1-7.2:1.0)
_USB_INTERFACE_RE = re.compile(r"^\d+-([\d.]+:\d+\.\d+)$")
_USB_BUS_RE = re.compile(r"^usb\d+$")

# Device numbers the former Linux UIDs are looked for at (see
# legacy_camera_uids)
LEGACY_VIDEO_NODES = 64


def linux_port_identity(dev_path):
    """
    Where a Linux video device (/dev/videoN) is attached, independent of N,
    which follows the order devices appear in: for a USB camera, its USB
    port (the controller's PCI address and the chain of hub ports, without
    the bus number) and interface; else the device's place in sysfs; then
    the node's index on the device. None if it isn't a video device node,
    or sysfs doesn't know it.
    """
    m = _VIDEO_NODE_RE.match(dev_path or "")
    if not m:
        return None
    node = os.path.join(SYSFS, "class", "video4linux", m.group(1))
    devices = os.path.join(os.path.realpath(SYSFS), "devices") + os.sep
    device = os.path.realpath(os.path.join(node, "device"))
    if not device.startswith(devices):
        return None
    parts = device[len(devices) :].split(os.sep)
    identity = "sysfs:" + "/".join(parts)
    buses = [i for i, part in enumerate(parts) if _USB_BUS_RE.match(part)]
    usb = _USB_INTERFACE_RE.match(parts[-1])
    if buses and usb:
        controller = "/".join(parts[: buses[-1]])
        identity = f"usb:{controller}:{usb.group(1)}"
    try:
        with open(os.path.join(node, "index")) as f:
            index = f.read().strip()
    except OSError:
        index = "0"
    return f"{identity}#{index}"


def _uid_path(path, backend_name):
    """
    The path that identifies a camera in its UID: on Linux, where it's
    attached (see linux_port_identity), so that its UID doesn't change with
    the order cameras are plugged in or found at boot; moved to another USB
    port, it's another camera. Elsewhere the path itself, which is stable:
    Windows' device path holds the camera's serial number (else its port),
    and macOS' unique ID its USB location.
    """
    if sys.platform.startswith("linux") and backend_name == "V4L2":
        identity = linux_port_identity(path)
        if identity:
            return identity
    return path


def get_camera_uid(cv_cam_info, platform_info):
    """
    Return a hex string that uniquely identifies a specific camera within the
    current application instance: the same each time it's connected to the
    same port, however many other cameras are connected, and in whatever
    order. If the camera is utilized by another application instance, then
    its identifier will be different.
    """
    assert isinstance(cv_cam_info, cv_enum_cams.CameraInfo)
    assert isinstance(platform_info, dict)

    # Generate unique hex string from key values representing the camera
    backend_name = getBackendName(cv_cam_info.backend)
    camera_uid = create_camera_uid(
        name=cv_cam_info.name,
        backend_name=backend_name,
        vid=cv_cam_info.vid,  # could be None
        pid=cv_cam_info.pid,  # could be None
        # Tells identical cameras apart (when vid==pid, e.g. Arducam)
        path=_uid_path(cv_cam_info.path, backend_name),
        instance_uid=platform_info["instance_uid"],
    )

    return camera_uid


def legacy_camera_uids(camera, instance_uid):
    """
    The UIDs a Linux camera (CameraInfo) had before they followed its USB
    port, when they hashed its /dev/videoN path, so changed with the order
    cameras appeared in: {UID: device path} for each device number it could
    have had, starting with its present one. Empty when its UID didn't
    change (other systems, or a camera sysfs doesn't place).
    """
    if not _VIDEO_NODE_RE.match(camera.path or ""):
        return {}

    def uid_at(path):
        return create_camera_uid(
            name=camera.name,
            backend_name=camera.backend_name,
            vid=camera.vid,
            pid=camera.pid,
            path=path,
            instance_uid=instance_uid,
        )

    if uid_at(camera.path) == camera.camera_uid:
        return {}  # not a port-based UID
    paths = [camera.path] + [
        f"/dev/video{n}" for n in range(LEGACY_VIDEO_NODES)
    ]
    uids = {}
    for path in paths:
        uids.setdefault(uid_at(path), path)
    return uids


def list_opencv_cameras(log=False, filter_dups=True):

    debug = logger.debug if log else lambda *args: None
    debug("Scanning for available cameras")

    # Get available platform info
    platform_info = get_platform_info()
    platform_name = platform_info["platform_name"]

    # Enumerating by backend results in cleaner indices
    cameras = []
    for i in cv_enum_cams.supported_backends:
        for info in cv_enum_cams.enumerate_cameras(i):
            camera_uid = get_camera_uid(info, platform_info)
            cameras.append(
                CameraInfo(
                    index=info.index,
                    name=info.name,
                    backend_code=info.backend,
                    backend_name=getBackendName(info.backend),
                    path=info.path,
                    vid=info.vid,
                    pid=info.pid,
                    platform_name=platform_name,
                    camera_uid=camera_uid,
                )
            )

    # Prefer V4L2 on Linux and MSMF on Windows (move them to beginning)
    preferred = {cv.CAP_V4L2, cv.CAP_MSMF}
    cameras = sorted(cameras, key=lambda x: x.backend_code not in preferred)

    # Log all results
    for info in cameras:
        debug("Available camera: %s", info)

    # Optionally filter out duplicates (leaving preferred backends)
    if filter_dups:
        seen = set()

        def filter_(info):

            # TODO: on windows, the MSMF/DSHOW paths are not strict dups, but
            # there it should be possible to remove them. For now just remove
            # the DSHOW cameras.
            if info.backend_code == cv.CAP_DSHOW:
                return False
            if "Surface Camera Rear" in info.name:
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
    with open(path, "w") as f:
        json.dump(cameras, f, indent=2)


# CameraInfo.index of a camera backed by a video file (see file_camera)
FILE_CAMERA_INDEX = -1


def file_camera(path, name=None):
    """
    A camera that plays a video file in a loop, at the file's frame rate.
    Useful for testing the pipeline without a webcam, or replaying video.
    """
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise ValueError(f"Video file not found: {path}")
    name = name or os.path.basename(path)
    return CameraInfo(
        index=FILE_CAMERA_INDEX,
        name=name,
        backend_code=cv.CAP_ANY,
        backend_name="FILE",
        path=path,
        vid=None,
        pid=None,
        platform_name=get_platform_info()["platform_name"],
        camera_uid=create_camera_uid(name=name, path=path, file=True),
    )


def find_camera(camera, cameras=None):
    """
    Find a camera by index, name, device path, or UID among the given
    cameras (default: all connected cameras). Raises ValueError if absent.
    """
    if isinstance(camera, CameraInfo):
        return camera
    try:
        camera = int(camera)
    except ValueError:
        pass
    if cameras is None:
        cameras = list_opencv_cameras()
    for c in cameras:
        if isinstance(camera, str):
            if camera in (c.name, c.path, c.camera_uid):
                return c
        elif isinstance(camera, int):
            if camera == c.index:
                return c
    raise ValueError(f"Camera not found: {camera}")


@contextmanager
def open_camera(index, backend=cv.CAP_ANY):
    cap = cv.VideoCapture(index, backend)
    if not cap.isOpened():
        raise RuntimeError("Cannot open camera")
    try:
        yield cap
    finally:
        # When everything done, release the capture
        cap.release()
        # cv.destroyAllWindows()


class ShmCameraBuffer(ShmRotatingBuffer):
    FRAME_DTYPE = np.uint8

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("size", DEFAULT_CAMERA_BUFFER_SIZE)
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
            logger.warning("Timestamp verification failed")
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
        (camera, timestamp, shm_name, buf_idx, rows, columns, channels) = (
            header
        )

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
        try:
            self._run(zmq_mgr)
        finally:
            # However the worker exits (e.g. the camera disconnected), it is
            # no longer streaming. Clearing the event keeps the server's
            # streaming status truthful.
            self.clear_ready_event()

    def _run(self, zmq_mgr):

        addr = get_event_sink_addr()
        socket = zmq_mgr.connect("PUB", addr)

        with ShmCameraBuffer(create=True) as shm:
            logger.debug("Created shared buffer for camera: %s", shm.name)

            # Get shared memory as a Numpy array
            cam_buf = shm.as_ndarray()
            assert cam_buf.ndim == 1 and len(cam_buf) == shm.size
            assert cam_buf.dtype == np.uint8

            cam_idx = self.cam_info.index
            backend = self.cam_info.backend_code
            camera_uid = self.cam_info.camera_uid

            logger.debug(
                "Connecting to camera %i (%s) with backend %i (%s) and UID %s",
                cam_idx,
                self.cam_info.name,
                backend,
                self.cam_info.backend_name,
                self.cam_info.camera_uid,
            )
            is_file = cam_idx == FILE_CAMERA_INDEX
            source = self.cam_info.path if is_file else cam_idx
            with open_camera(source, backend) as cap:
                if not is_file:
                    fourcc = cv.VideoWriter_fourcc(*"MJPG")
                    cap.set(cv.CAP_PROP_FOURCC, fourcc)
                    cap.set(cv.CAP_PROP_FRAME_WIDTH, 640)
                    cap.set(cv.CAP_PROP_FRAME_HEIGHT, 480)
                    cap.set(cv.CAP_PROP_FPS, 30)  # may not be respected

                W = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
                H = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
                fps = int(cap.get(cv.CAP_PROP_FPS))  # note: might be wrong
                logger.debug("Camera connected: %ix%i @ %sfps", W, H, fps)

                # Video files play at their own frame rate, in a loop
                frame_interval = 1 / (fps or 30) if is_file else 0
                next_frame_time = time.monotonic()

                prev_now = None
                read_attempts = 0
                ready_triggered = False
                while self.keep_running():
                    if is_file:
                        delay = next_frame_time - time.monotonic()
                        if delay > 0:
                            time.sleep(delay)
                        next_frame_time += frame_interval

                    # Capture frame-by-frame
                    ret, frame = cap.read()
                    if not ret and is_file:
                        cap.set(cv.CAP_PROP_POS_FRAMES, 0)  # rewind
                        ret, frame = cap.read()
                    if not ret:
                        # TODO: reconnect? signal to main process to restart?
                        logger.warning(
                            "Could not grab frames from camera %i.%i",
                            backend,
                            cam_idx,
                        )
                        read_attempts += 1
                        if read_attempts >= 3:
                            logger.error(
                                "Camera %i.%i stopped delivering frames",
                                backend,
                                cam_idx,
                            )
                            break
                        else:
                            time.sleep(0.5)
                            continue
                    # Only consecutive failures count
                    read_attempts = 0
                    assert frame.dtype == np.uint8 and frame.ndim == 3
                    assert frame.shape[2] < 256

                    # Get a unique timestamp of the frame in milliseconds.
                    now = get_now_ms()

                    # Signal "ready" as soon as first frame comes in
                    if not ready_triggered:
                        self.trigger_ready_event()
                        ready_triggered = True

                    # Skip frame in the unlikely event that it shares the same
                    # timestamp as a previous frame. This can cause problems
                    # downstream.
                    if now == prev_now:
                        logger.warning("Duplicate camera frame timestamp")
                        continue
                    prev_now = now

                    rows, cols, chans = frame.shape
                    try:
                        buf_idx = shm.add_frame(frame, now)
                    except AttributeError:
                        logger.error(
                            "Failed to add camera frame to shared memory"
                        )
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
                    socket.send_multipart([CAMERA_FRAME_EVENT, header])
