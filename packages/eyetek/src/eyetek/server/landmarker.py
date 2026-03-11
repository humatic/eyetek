import logging
# import rich
import queue
import time
# import zmq

# from contextlib import ExitStack, contextmanager
# from multiprocessing.managers import SharedMemoryManager

from eyetek.common.multiproc import ZmqProcMethod

from .addresses import CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR
from .camera import (
    CameraFrameServer,
    unpack_camera_uid,
    unpack_frame_header,
    )
from .mediapipe import (
    cv_to_mp,
    get_face_landmarker,
    get_pose_landmarker,
    )


logger = logging.getLogger(__name__)


RESULT_TYPE_FACE = 1
RESULT_TYPE_POSE = 2


class CameraLandmarkers:

    def __init__(self, face=True, pose=True, timeout=30):
        self.face = face
        self.pose = pose
        self.timeout = timeout
        self._landmarkers = {}  # camera => loaded landmarker models
        self._last_call = {}    # camera => timestamp
        self._queue = queue.Queue()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        logger.debug('Closing landmarkers')
        self.cleanup(force=True, exit_args=args)

    def _callback(self, *args):
        self._queue.put_nowait(args)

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
            self.start_thread(LandmarkOutputHandler)

            while self.keep_running():

                time.sleep(0.3)

                if cam_socket.poll(200):

                    # Receive latest camera frame message
                    cam_uid, header = cam_socket.recv_multipart()
                    cam_uid = unpack_camera_uid(cam_uid)
                    header = unpack_frame_header(header)

                    # Get frame timestamp in milliseconds
                    assert len(header) == 6
                    frame_ts = header[2]  # nanoseconds
                    frame_ts_ms = int(frame_ts / 1e6)

                    # Retrieve frame data from shared memory
                    frame = frame_server.get_frame(header)

                    # Pass frame to landmarkers
                    mp_frame = cv_to_mp(frame)
                    landmarkers.detect_async(
                        cam_uid, mp_frame, frame_ts_ms)

                # Cleanup unused landmarkers after
                landmarkers.cleanup()


class LandmarkOutputHandler(ZmqProcMethod):

    def run(self, zmq_mgr):

        socket = zmq_mgr.bind('PUB', LANDMARK_PUB_ADDR)

        while self.keep_running():

            time.sleep(1)
            print('here')

        logger.debug('Exiting landmark output handler')
