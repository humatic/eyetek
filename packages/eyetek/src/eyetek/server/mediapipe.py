import cv2 as cv
import mediapipe as mp

from eyetek.sandbox.assets import get_asset_path


BaseOptions = mp.tasks.BaseOptions
VisionRunningMode = mp.tasks.vision.RunningMode
FaceLandmarker = mp.tasks.vision.FaceLandmarker
FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
# FaceLandmarkerResult = mp.tasks.vision.FaceLandmarkerResult
PoseLandmarker = mp.tasks.vision.PoseLandmarker
PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
# PoseLandmarkerResult = mp.tasks.vision.PoseLandmarkerResult


def cv_to_mp(frame):
    """
    Convert the OpenCV BGR frame (default output) to a MediaPipe Image object.
    """

    # Convert from BGR to RGB
    frame_rgb = cv.cvtColor(frame, cv.COLOR_BGR2RGB)

    # Convert the OpenCV frame to a MediaPipe Image object
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)

    return mp_image


def get_face_landmarker(result_callback):
    """
    Return the face landmarker model as a context manager. API docs:
    https://ai.google.dev/edge/api/mediapipe/python/mp/tasks/vision/FaceLandmarker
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
    Return the pose landmarker model as a context manager. API docs:
    https://ai.google.dev/edge/api/mediapipe/python/mp/tasks/vision/PoseLandmarker
    """

    model_path = get_asset_path('pose_landmarker.task')
    options = PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=VisionRunningMode.LIVE_STREAM,
        output_segmentation_masks=True,
        result_callback=result_callback)

    return PoseLandmarker.create_from_options(options)
