import mediapipe as mp
import time

from ..assets import get_asset_path
from ..utils import EWA


BaseOptions = mp.tasks.BaseOptions
VisionRunningMode = mp.tasks.vision.RunningMode
FaceLandmarker = mp.tasks.vision.FaceLandmarker
FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
# FaceLandmarkerResult = mp.tasks.vision.FaceLandmarkerResult
PoseLandmarker = mp.tasks.vision.PoseLandmarker
PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
# PoseLandmarkerResult = mp.tasks.vision.PoseLandmarkerResult


def get_time_ms():
    # Return elapsed milliseconds using perf_counter for highest resolution
    return int(1000 * time.perf_counter())


def cv_to_mp(frame_rgb):
    """
    Convert the OpenCV frame to a MediaPipe Image object.
    """
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
    return mp_image


def get_face_landmarker(result_callback):
    """
    Return the face landmarker model as a context manager.
    """

    model_path = get_asset_path('face_landmarker.task')
    options = FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=VisionRunningMode.LIVE_STREAM,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
        result_callback=result_callback)

    return FaceLandmarker.create_from_options(options)


def get_pose_landmarker(result_callback):
    """
    Return the pose landmarker model as a context manager.
    """

    model_path = get_asset_path('pose_landmarker.task')
    options = PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=VisionRunningMode.LIVE_STREAM,
        output_segmentation_masks=True,
        result_callback=result_callback)

    return PoseLandmarker.create_from_options(options)


class BaseThrottledLandmarker:

    def __init__(self, callback, get_landmarker):
        self._callback = callback
        self._landmarker = get_landmarker(self._result_callback)
        self._delay_ewa = EWA(0.3)
        self._last_request_ms = 0
        self._margin_ms = 5

    def __enter__(self):
        self._landmarker.__enter__()
        return self

    def __exit__(self, *args):
        self._landmarker.__exit__(*args)

    def _result_callback(self, result, output_image, timestamp_ms):
        self._delay_ewa.report(get_time_ms() - timestamp_ms)
        self._callback(result, output_image, timestamp_ms)

    def detect_async(self, *args, **kwargs):
        self._last_request_ms = get_time_ms()
        self._landmarker.detect_async(*args, **kwargs)

    def is_ready(self):
        avg_delay = self._delay_ewa.value
        if avg_delay is None:
            return True
        elapsed = get_time_ms() - self._last_request_ms
        return elapsed >= avg_delay - self._margin_ms


class ThrottledFaceLandmarker(BaseThrottledLandmarker):

    def __init__(self, callback):
        super().__init__(callback, get_face_landmarker)


class ThrottledPoseLandmarker(BaseThrottledLandmarker):

    def __init__(self, callback):
        super().__init__(callback, get_pose_landmarker)
