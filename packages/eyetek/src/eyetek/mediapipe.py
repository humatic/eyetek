import cv2 as cv
import mediapipe as mp
import numpy as np

from .assets import get_mediapipe_model_path


BaseOptions = mp.tasks.BaseOptions
VisionRunningMode = mp.tasks.vision.RunningMode
FaceLandmarker = mp.tasks.vision.FaceLandmarker
FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
FaceLandmarkerResult = mp.tasks.vision.FaceLandmarkerResult
PoseLandmarker = mp.tasks.vision.PoseLandmarker
PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
PoseLandmarkerResult = mp.tasks.vision.PoseLandmarkerResult


FACE_RESULT_SIZE_IN_BYTES = 5736 + 208 + 64
POSE_RESULT_SIZE_IN_BYTES = 2 * 396

FACE_BLENDSHAPE_CATEGORIES = [
    "_neutral",
    "browDownLeft",
    "browDownRight",
    "browInnerUp",
    "browOuterUpLeft",
    "browOuterUpRight",
    "cheekPuff",
    "cheekSquintLeft",
    "cheekSquintRight",
    "eyeBlinkLeft",
    "eyeBlinkRight",
    "eyeLookDownLeft",
    "eyeLookDownRight",
    "eyeLookInLeft",
    "eyeLookInRight",
    "eyeLookOutLeft",
    "eyeLookOutRight",
    "eyeLookUpLeft",
    "eyeLookUpRight",
    "eyeSquintLeft",
    "eyeSquintRight",
    "eyeWideLeft",
    "eyeWideRight",
    "jawForward",
    "jawLeft",
    "jawOpen",
    "jawRight",
    "mouthClose",
    "mouthDimpleLeft",
    "mouthDimpleRight",
    "mouthFrownLeft",
    "mouthFrownRight",
    "mouthFunnel",
    "mouthLeft",
    "mouthLowerDownLeft",
    "mouthLowerDownRight",
    "mouthPressLeft",
    "mouthPressRight",
    "mouthPucker",
    "mouthRight",
    "mouthRollLower",
    "mouthRollUpper",
    "mouthShrugLower",
    "mouthShrugUpper",
    "mouthSmileLeft",
    "mouthSmileRight",
    "mouthStretchLeft",
    "mouthStretchRight",
    "mouthUpperUpLeft",
    "mouthUpperUpRight",
    "noseSneerLeft",
    "noseSneerRight",
]
assert len(FACE_BLENDSHAPE_CATEGORIES) == 52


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

    model_path = get_mediapipe_model_path("face_landmarker.task")
    options = FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=VisionRunningMode.LIVE_STREAM,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
        result_callback=result_callback,
    )

    return FaceLandmarker.create_from_options(options)


def get_pose_landmarker(result_callback):
    """
    Return the pose landmarker model as a context manager. API docs:
    https://ai.google.dev/edge/api/mediapipe/python/mp/tasks/vision/PoseLandmarker
    """

    model_path = get_mediapipe_model_path("pose_landmarker_lite.task")
    options = PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=VisionRunningMode.LIVE_STREAM,
        output_segmentation_masks=False,  # unused, and costly
        result_callback=result_callback,
    )

    return PoseLandmarker.create_from_options(options)


def is_result_empty(result):
    if isinstance(result, FaceLandmarkerResult):
        return len(result.face_landmarks) == 0
    if isinstance(result, PoseLandmarkerResult):
        return len(result.pose_landmarks) == 0
    return False


def get_face_result_blendshape_categories(result, index=0):
    return [x.category_name for x in result.face_blendshapes[index]]


def face_result_to_np(result, index=0):
    """
    Extract data from FaceLandmarkerResult at the given index into Numpy
    arrays. Raise an IndexError if the result is empty at the index.
    """
    assert isinstance(result, FaceLandmarkerResult)
    dtype = np.float32

    landmarks = result.face_landmarks[index]
    landmarks = np.array([[p.x, p.y, p.z] for p in landmarks], dtype=dtype)
    assert landmarks.shape[:] == (478, 3)

    blendshapes = result.face_blendshapes[index]
    blendshapes = np.array([x.score for x in blendshapes], dtype=dtype)
    assert blendshapes.shape[:] == (52,)

    transforms = result.facial_transformation_matrixes[index].astype(dtype)
    assert transforms.shape[:] == (4, 4)

    return landmarks, blendshapes, transforms


def pose_result_to_np(result, index=0):
    """
    Extract data from PoseLandmarkerResult at the given index into Numpy
    arrays. Raise an IndexError if the result is empty at the index.
    """
    assert isinstance(result, PoseLandmarkerResult)
    dtype = np.float32

    landmarks = result.pose_landmarks[index]
    landmarks = np.array([[p.x, p.y, p.z] for p in landmarks], dtype=dtype)
    assert landmarks.shape[:] == (33, 3)

    world_landmarks = result.pose_world_landmarks[index]
    world_landmarks = np.array(
        [[p.x, p.y, p.z] for p in world_landmarks], dtype=dtype
    )
    assert world_landmarks.shape[:] == (33, 3)

    return landmarks, world_landmarks


def face_result_to_bytes(result):

    try:
        landmarks, blendshapes, transforms = face_result_to_np(result)
    except IndexError:
        return b""

    landmarks = landmarks.data.tobytes()
    assert len(landmarks) == 5736

    blendshapes = blendshapes.data.tobytes()
    assert len(blendshapes) == 208

    transforms = transforms.data.tobytes()
    assert len(transforms) == 64

    data = landmarks + blendshapes + transforms
    assert len(data) == FACE_RESULT_SIZE_IN_BYTES

    return data


def pose_result_to_bytes(result):

    try:
        landmarks, world_landmarks = pose_result_to_np(result)
    except IndexError:
        return b""

    landmarks = landmarks.data.tobytes()
    assert len(landmarks) == 396

    world_landmarks = world_landmarks.data.tobytes()
    assert len(world_landmarks) == 396

    data = landmarks + world_landmarks
    assert len(data) == POSE_RESULT_SIZE_IN_BYTES

    return data


def bytes_to_face_result_np(data, copy=False):

    assert len(data) == FACE_RESULT_SIZE_IN_BYTES

    i = 5736
    j = i + 208
    landmarks, blendshapes, transforms = data[:i], data[i:j], data[j:]

    landmarks = np.ndarray((478, 3), dtype=np.float32, buffer=landmarks)
    blendshapes = np.ndarray((52,), dtype=np.float32, buffer=blendshapes)
    transforms = np.ndarray((4, 4), dtype=np.float32, buffer=transforms)

    if copy:
        landmarks = landmarks.copy()
        blendshapes = blendshapes.copy()
        transforms = transforms.copy()

    return landmarks, blendshapes, transforms


def bytes_to_pose_result_np(data, copy=False):

    assert len(data) == POSE_RESULT_SIZE_IN_BYTES

    landmarks, world_landmarks = data[:396], data[396:]

    landmarks = np.ndarray((33, 3), dtype=np.float32, buffer=landmarks)
    world_landmarks = np.ndarray(
        (33, 3), dtype=np.float32, buffer=world_landmarks
    )

    if copy:
        landmarks = landmarks.copy()
        world_landmarks = world_landmarks.copy()

    return landmarks, world_landmarks
