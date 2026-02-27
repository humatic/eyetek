import logging
# import rich
import queue
import time
# import zmq

# from contextlib import ExitStack, contextmanager
# from multiprocessing.managers import SharedMemoryManager

from eyetek.common.multiproc import ZmqProcMethod


from eyetek.sandbox.apps.mediapipe import (
    ThrottledFaceLandmarker,
    ThrottledPoseLandmarker,
    )


logger = logging.getLogger(__name__)


class CameraLandmarkers:

    def __init__(self, face=True, pose=True, timeout=30):
        self.face = face
        self.pose = pose
        self.timeout = timeout
        self._landmarkers = {}  # camera => loaded landmarker models
        self._last_call = {}    # camera => timestamp
        self._face_queue = queue.Queue()
        self._pose_queue = queue.Queue()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cleanup(force=True, exit_args=args)

    def _face_callback(self, *args):
        self._face_queue.put_nowait(args)

    def _pose_callback(self, *args):
        self._pose_queue.put_nowait(args)

    def register(self, cam_id):

        # TODO: landmarker.__enter__() returns self, so don't need managers

        face_landmarker_mgr = None
        face_landmarker = None
        if self.face:
            def face_callback(*args):
                self._face_callback((cam_id, *args))
            face_landmarker_mgr = ThrottledFaceLandmarker(face_callback)
            face_landmarker = face_landmarker_mgr.__enter__()

        pose_landmarker_mgr = None    
        pose_landmarker = None
        if self.pose:
            def pose_callback(*args):
                self._pose_callback((cam_id, *args))
            pose_landmarker_mgr = ThrottledPoseLandmarker(pose_callback)
            pose_landmarker = pose_landmarker_mgr.__enter__()

        tup = (
            face_landmarker,
            pose_landmarker,
            face_landmarker_mgr,
            pose_landmarker_mgr,
            )
        self._landmarkers[cam_id] = tup

        return tup

    def cleanup(self, force=False, exit_args=None):
        cam_ids = self._landmarkers.keys() | self._last_call.keys()
        now = time.perf_counter()
        exit_args = exit_args or (None, None, None)  # __exit__(args)
        for id_ in cam_ids:
            t = self._last_call.get(id_, 0)
            if force or (t + self.timeout <= now):
                # Exit landmarker contexts
                self._last_call.pop(id_, 0)
                tup = self._landmarkers.pop(id_, None)
                if tup:
                    for mgr in tup[2:]:
                        if mgr:
                            mgr.__exit__(*exit_args)

    def get(self, cam_id):
        tup = self._landmarkers.get(cam_id)
        if tup is None:
            tup = self._register(cam_id)
        return tup

    def detect_async(self, cam_id, *args):

        # Get loaded landmarkers
        face_landmarker, pose_landmarker = self.get(cam_id)[:2]

        # Send image data to perform face/ pose landmarking
        if face_landmarker and face_landmarker.is_ready():
            face_landmarker.detect_async(*args)
        if pose_landmarker and pose_landmarker.is_ready():
            pose_landmarker.detect_async(*args)

        # Track current time for auto-cleanup
        self._last_call[cam_id] = time.perf_counter()


class LandmarkWorker(ZmqProcMethod):

    def __init__(self, *args, face=True, pose=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.face = face
        self.pose = pose
        self._cleanup_timeout = 30  # seconds

    def run(self, zmq_mgr):

        with CameraLandmarkers(face=self.face, pose=self.pose) as landmarkers:
            while self.keep_running():

                # Get latest frames and corresponding landmarkers
                # Instantiate new landmarks for new cameras if needed
                # Cleanup unused landmarkers after

                pass
