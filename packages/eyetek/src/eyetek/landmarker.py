import logging

# import numpy as np
# import rich
import time
# import zmq

from queue import Queue, Empty

from eyetek.common import ShmCacheServer, ShmRotatingBuffer, ZmqProcMethod

from .addresses import get_event_sink_addr
from .camera import CameraFrameServer
from .event_proxy import (
    FACE_RESULT_EVENT,
    POSE_RESULT_EVENT,
    subscribe_events,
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
from .messages import (
    CameraFrameHeader,
    LandmarkResultHeader,
)


logger = logging.getLogger(__name__)


DEFAULT_LANDMARK_BUFFER_SIZE = 100 * (
    16 + FACE_RESULT_SIZE_IN_BYTES + POSE_RESULT_SIZE_IN_BYTES
)


class CameraLandmarkers:
    """
    The face and pose landmarkers of each camera, loaded as its frames
    arrive. Pose landmarking runs on every camera, or only on those in
    `pose_cameras` (UIDs) when given.
    """

    def __init__(self, face=True, pose=True, pose_cameras=None, timeout=30):
        self.face = face
        self.pose = pose
        self.pose_cameras = None if pose_cameras is None else set(pose_cameras)
        self.timeout = timeout  # seconds
        self._landmarkers = {}  # camera => loaded landmarker models
        self._last_call = {}  # camera => timestamp
        self.queue = Queue()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        logger.debug("Closing landmarkers")
        self.cleanup(force=True, exit_args=args)

    def _callback(self, *args):
        self.queue.put_nowait(args)

    def register(self, cam_uid):

        face_marker = None
        if self.face:

            def callback(*args):
                result_type = LandmarkResultHeader.RESULT_TYPE_FACE
                self._callback(result_type, cam_uid, *args)

            # Note: landmarker.__enter__() returns self
            face_marker = get_face_landmarker(callback).__enter__()

        pose_marker = None
        if self.pose and (
            self.pose_cameras is None or cam_uid in self.pose_cameras
        ):

            def callback(*args):
                result_type = LandmarkResultHeader.RESULT_TYPE_POSE
                self._callback(result_type, cam_uid, *args)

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

        # -------------------------------------------------------------------#
        # TODO: `detect_async` easily hung on RPi5 with mediapipe 0.10.18
        # (see mediapipe#5466). If it still does with 1.x, replace it with
        # synchronous `detect` and handle concurrency and backpressure with
        # own threading solution.
        # -------------------------------------------------------------------#

        if face_marker:
            face_marker.detect_async(*args)
        if pose_marker:
            pose_marker.detect_async(*args)

        # Track current time for auto-cleanup
        self._last_call[cam_uid] = time.perf_counter()


class ShmLandmarkBuffer(ShmRotatingBuffer):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("size", DEFAULT_LANDMARK_BUFFER_SIZE)
        super().__init__(*args, **kwargs)

    def add_result(self, result_type, result, timestamp):

        # Get result as byte string
        if result_type == LandmarkResultHeader.RESULT_TYPE_FACE:
            data = face_result_to_bytes(result)
        elif result_type == LandmarkResultHeader.RESULT_TYPE_POSE:
            data = pose_result_to_bytes(result)
        else:
            raise ValueError("Unexpected result type")

        return self.append_data(data, timestamp), len(data)

    def get_result(self, header, copy=False):

        assert isinstance(header, LandmarkResultHeader)
        buf_idx = header.buf_idx
        timestamp = header.timestamp
        size = header.size

        # Skip retrieval if result is known to be empty
        if not size:
            return None

        # Retrieve data from shared memory
        try:
            data = self.get_data(buf_idx, size, timestamp)
        except AttributeError:
            return None
        if data is None:
            # Return zeros if timestamps don't match
            logger.warning("Timestamp verification failed")
            return None

        # Get data as numpy arrays
        if header.is_face_result:
            return bytes_to_face_result_np(data, copy=copy)
        elif header.is_pose_result:
            return bytes_to_pose_result_np(data, copy=copy)
        else:
            raise ValueError("Unexpected result type")


class LandmarkDataServer(ShmCacheServer):
    SHM_BUFFER_CLASS = ShmLandmarkBuffer

    def get_result(self, header, copy=False):

        # Unpack header
        if isinstance(header, bytes):
            header = LandmarkResultHeader.unpack(header)

        # Get shared memory object
        shm = self.get_or_connect(header.shm_name)

        # Retrieve data from memory
        return shm.get_result(header, copy=copy)


class LandmarkOutputHandler(ZmqProcMethod):
    def __init__(self, *args, queue=None, **kwargs):
        super().__init__(*args, **kwargs)
        assert isinstance(queue, Queue)
        self._queue = queue

    def run(self, zmq_mgr):

        sink_addr = get_event_sink_addr()
        socket = zmq_mgr.connect("PUB", sink_addr)

        with ShmLandmarkBuffer(create=True) as shm:
            logger.debug("Created shared buffer for landmarkers: %s", shm.name)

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
                header = LandmarkResultHeader(
                    camera=cam_uid,
                    timestamp=timestamp,
                    shm_name=shm.name,
                    buf_idx=buf_idx,
                    size=size,
                    result_type=result_type,
                )

                if header.is_face_result:
                    msg_type = FACE_RESULT_EVENT
                elif header.is_pose_result:
                    msg_type = POSE_RESULT_EVENT
                else:
                    raise ValueError("Unexpected result type")

                socket.send_multipart([msg_type, header.pack()])


class LandmarkWorker(ZmqProcMethod):
    def __init__(
        self, *args, face=True, pose=True, pose_cameras=None, **kwargs
    ):
        super().__init__(*args, **kwargs)
        self.face = face
        self.pose = pose
        self.pose_cameras = pose_cameras

    def run(self, zmq_mgr):

        with self.new_exit_stack():
            socket = subscribe_events(zmq_mgr, camera_frame=True)

            frame_server = self.enter_context(CameraFrameServer())

            landmarkers = self.enter_context(
                CameraLandmarkers(
                    face=self.face,
                    pose=self.pose,
                    pose_cameras=self.pose_cameras,
                )
            )

            # Start thread to handle output queue
            self.start_thread(LandmarkOutputHandler, queue=landmarkers.queue)

            while self.keep_running():
                if socket.poll(200):
                    # Receive latest camera frame message
                    _, msg = socket.recv_multipart()
                    header = CameraFrameHeader.unpack(msg)
                    cam_uid = header.camera

                    # Get frame timestamp in milliseconds
                    frame_ts = header.timestamp  # timestamp in ms

                    # Retrieve frame data from shared memory
                    frame = frame_server.get_frame(header)

                    # Pass frame to landmarkers
                    mp_frame = cv_to_mp(frame)
                    # WARNING: this can hang; see TODO above
                    landmarkers.detect_async(cam_uid, mp_frame, frame_ts)

                # Cleanup unused landmarkers after
                landmarkers.cleanup()
