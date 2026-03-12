import logging
# import numpy as np
# import rich
import struct
import time
# import zmq

from queue import Queue, Empty

from eyetek.common.multiproc import ZmqProcMethod
from eyetek.common.shared_mem import ShmRotatingBuffer, ShmCacheServer

from .addresses import CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR
from .camera import (
    CameraFrameServer,
    # unpack_camera_uid,
    unpack_frame_header,
    )
from .mediapipe import (
    cv_to_mp,
    get_face_landmarker,
    get_pose_landmarker,
    face_result_to_bytes,
    pose_result_to_bytes,
    bytes_to_face_result_np,
    bytes_to_pose_result_np,
    FACE_RESULT_SIZE_IN_BYTES,
    POSE_RESULT_SIZE_IN_BYTES,
    )


logger = logging.getLogger(__name__)


RESULT_TYPE_FACE = 1
RESULT_TYPE_POSE = 2


DEFAULT_LANDMARK_BUFFER_SIZE = 100 * (
    16 + FACE_RESULT_SIZE_IN_BYTES + POSE_RESULT_SIZE_IN_BYTES)


# buffer index (4)
# timestamp (8)
# size (4)
# result type (1)
LANDMARK_RESULT_HEADER_FORMAT = '<IQIB'


def pack_result_header(shm_id, *args):
    return struct.pack(LANDMARK_RESULT_HEADER_FORMAT, *args) + shm_id.encode()


def unpack_result_header(buf):
    buf, shm_id = buf[:17], buf[17:]
    args = struct.unpack(LANDMARK_RESULT_HEADER_FORMAT, buf)
    return (shm_id.decode(), *args)


class CameraLandmarkers:

    def __init__(self, face=True, pose=True, timeout=30):
        self.face = face
        self.pose = pose
        self.timeout = timeout
        self._landmarkers = {}  # camera => loaded landmarker models
        self._last_call = {}    # camera => timestamp
        self.queue = Queue()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        logger.debug('Closing landmarkers')
        self.cleanup(force=True, exit_args=args)

    def _callback(self, *args):
        self.queue.put_nowait(args)

    def register(self, cam_uid):

        face_marker = None
        if self.face:
            def callback(*args):
                self._callback(RESULT_TYPE_FACE, cam_uid, *args)
            # Note: landmarker.__enter__() returns self
            face_marker = get_face_landmarker(callback).__enter__()

        pose_marker = None
        if self.pose:
            def callback(*args):
                self._callback(RESULT_TYPE_POSE, cam_uid, *args)
            # Note: landmarker.__enter__() returns self
            pose_marker = get_pose_landmarker(callback).__enter__()

        tup = (face_marker, pose_marker)
        self._landmarkers[cam_uid] = tup

        return tup

    def cleanup(self, force=False, exit_args=None):
        cam_uids = self._landmarkers.keys() | self._last_call.keys()
        now = time.perf_counter()
        exit_args = exit_args or (None, None, None)  # __exit__(args)
        for id_ in cam_uids:
            t = self._last_call.get(id_, 0)
            if force or (t + self.timeout <= now):
                # Exit landmarker contexts
                self._last_call.pop(id_, 0)
                markers = self._landmarkers.pop(id_, [])
                for m in markers:
                    if m:
                        m.__exit__(*exit_args)

    def get(self, cam_uid):
        tup = self._landmarkers.get(cam_uid)
        if tup is None:
            tup = self.register(cam_uid)
        return tup

    def detect_async(self, cam_uid, *args):

        # Get loaded landmarkers
        face_marker, pose_marker = self.get(cam_uid)

        # Send image data to perform face/ pose landmarking.
        # Note: According to the mediapipe docs for detect_async: To lower the
        # overall latency, face/ pose landmarker may drop the input images if
        # needed. In other words, it's not guaranteed to have output per input
        # image.
        if face_marker:
            face_marker.detect_async(*args)
        if pose_marker:
            pose_marker.detect_async(*args)

        # Track current time for auto-cleanup
        self._last_call[cam_uid] = time.perf_counter()


class ShmLandmarkBuffer(ShmRotatingBuffer):

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('size', DEFAULT_LANDMARK_BUFFER_SIZE)
        super().__init__(*args, **kwargs)

    def add_result(self, result_type, result, timestamp):

        # Get result as byte string
        if result_type == RESULT_TYPE_FACE:
            data = face_result_to_bytes(result)
        elif result_type == RESULT_TYPE_POSE:
            data = pose_result_to_bytes(result)
        else:
            raise ValueError('Unexpected result type')

        return self.append_data(data, timestamp), len(data)

    def get_result(self, result_type, i, timestamp, size, copy=False):

        # Skip retrieval if result is known to be empty
        if not size:
            return None

        # Retrieve data from shared memory
        data = self.get_data(i, size, timestamp)
        if data is None:
            # Return zeros if timestamps don't match
            logger.warning('Timestamp verification failed')
            return None

        # Get data as numpy arrays
        if result_type == RESULT_TYPE_FACE:
            return bytes_to_face_result_np(data, copy=copy)
        elif result_type == RESULT_TYPE_POSE:
            return bytes_to_pose_result_np(data, copy=copy)
        else:
            raise ValueError('Unexpected result type')


class LandmarkDataServer(ShmCacheServer):

    SHM_BUFFER_CLASS = ShmLandmarkBuffer

    def get_result(self, header, copy=False):

        # Unpack header
        if isinstance(header, bytes):
            header = unpack_result_header(header)
        shm_id, buf_idx, timestamp, size, result_type = header

        # Get shared memory object
        shm = self.get_or_connect(shm_id)

        # Retrieve data from memory
        return shm.get_result(result_type, buf_idx, timestamp, size, copy=copy)


class LandmarkOutputHandler(ZmqProcMethod):

    def __init__(self, *args, queue=None, **kwargs):
        super().__init__(*args, **kwargs)
        assert isinstance(queue, Queue)
        self._queue = queue

    def run(self, zmq_mgr):

        socket = zmq_mgr.bind('PUB', LANDMARK_PUB_ADDR)

        with ShmLandmarkBuffer(create=True) as shm:
            logger.debug('Created shared buffer for landmarkers: %s', shm.name)

            while self.keep_running():

                # Pull latest result from queue
                try:
                    item = self._queue.get(block=True, timeout=0.2)
                except Empty:
                    continue

                # Unpack result
                result_type, cam_uid, result, image, timestamp = item

                # Add result to shared memory
                buf_idx, size = shm.add_result(result_type, result, timestamp)

                # Publish result header to socket
                header = pack_result_header(
                    shm.name, buf_idx, timestamp, size, result_type)
                socket.send_multipart([cam_uid, header])

        logger.debug('Exiting landmark output handler')


class LandmarkWorker(ZmqProcMethod):

    def __init__(self, *args, face=True, pose=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.face = face
        self.pose = pose

    def run(self, zmq_mgr):

        with self.new_exit_stack():

            cam_socket = zmq_mgr.subscribe(CAMERA_PUB_ADDR)

            frame_server = self.enter_context(CameraFrameServer())

            landmarkers = self.enter_context(
                CameraLandmarkers(face=self.face, pose=self.pose))

            # Start thread to handle output queue
            self.start_thread(LandmarkOutputHandler, queue=landmarkers.queue)

            while self.keep_running():

                if cam_socket.poll(200):

                    # Receive latest camera frame message
                    cam_uid, header = cam_socket.recv_multipart()
                    # cam_uid = unpack_camera_uid(cam_uid)
                    header = unpack_frame_header(header)

                    # Get frame timestamp in milliseconds
                    assert len(header) == 6
                    frame_ts = header[2]  # timestamp in ms

                    # Retrieve frame data from shared memory
                    frame = frame_server.get_frame(header)

                    # Pass frame to landmarkers
                    mp_frame = cv_to_mp(frame)
                    landmarkers.detect_async(cam_uid, mp_frame, frame_ts)

                # Cleanup unused landmarkers after
                landmarkers.cleanup()
