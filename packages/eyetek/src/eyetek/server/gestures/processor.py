import logging
import numpy as np
import rich  # noqa: F401
import torch

from ..messages import RawGesture, DiscreteGesture
from ..utils import EWMA
from .data import get_extractor
from .model import load_gesture_models, load_latest_gesture_models
from .types import (
    Gesture,
    GestureState,
    as_gesture,
    HEAD_TILT_EITHER_DEPENDS,
    BLINK_EITHER_DEPENDS,
    )


logger = logging.getLogger(__name__)


__all__ = [
    "GestureProcessor",
    "RawGestureAggregator",
    ]


class GestureProcessor:
    """Run labeled models on a single live frame using paired extractors."""

    def __init__(self, model_paths=None, gestures=None):
        self._gestures = [as_gesture(x) for x in (gestures or [])]
        self._model_paths = model_paths
        self._models = {}  # lazy load

    def initialize(self):

        if self._model_paths:
            models = load_gesture_models(
                self._model_paths, gestures=self._gestures)
        else:
            models = load_latest_gesture_models(gestures=self._gestures)

        self._models = {}
        for model, cam_uid, gesture_str in models:
            logger.debug("Loading %s model for camera %s", gesture_str, cam_uid)  # noqa: E501
            gesture = Gesture[gesture_str].value  # to integer ID
            extractor = get_extractor(gesture_str, cam_uid=cam_uid)
            device = next(model.parameters()).device
            self._models.setdefault(cam_uid, []).append(
                (model, gesture, extractor, device))

        if not self._models:
            logger.warning("Zero gesture models loaded")

    def _exec_camera_models(self, cam_uid, header_arr, **kwargs):

        msg_arr = []
        for model, gesture, extractor, device in self._models[cam_uid]:

            signals = extractor.extract_live(**kwargs)
            if signals is None:
                continue
            signals = torch.from_numpy(signals).to(device)
            assert signals.dtype == torch.float32
            output = model(signals)  # in [0, 1] by construction
            output = output.tolist()  # also moved to cpu
            assert len(header_arr) == len(output)
            msg_arr += [
                RawGesture(
                    camera=cam_uid,
                    timestamp=h.timestamp,
                    type=gesture,
                    signal=x[0],
                    variance=0.0,  # model no longer estimates variance
                    # uid=sig.id,
                    )
                for h, x in zip(header_arr, output)]

        return msg_arr

    def _get_gestures_from_face_results(self, face_results):

        # Sort results by camera
        camera_data = {}
        for header, result in face_results:
            cam_uid = header.camera
            assert cam_uid in self._models
            timestamp = header.timestamp
            _, blendshapes, transforms = result
            camera_data.setdefault(cam_uid, []).append(
                (header, timestamp, blendshapes, transforms))

        # Extract and process in batches
        msg_arr = []
        for cam_uid, arr in camera_data.items():

            # Stack into batches
            header_arr, ts_arr, blendshapes, transforms = zip(*arr)
            ts_arr = np.stack(ts_arr, 0)
            blendshapes = np.stack(blendshapes, 0)
            transforms = np.stack(transforms, 0)

            # For each matching gesture model...
            msg_arr += self._exec_camera_models(
                cam_uid,
                header_arr=header_arr,
                timestamp=ts_arr,
                face_blendshapes=blendshapes,
                face_transforms=transforms,
                # pose_landmarks=None,
                )

        return msg_arr

    def _get_gestures_from_pose_results(self, pose_results):

        # Sort results by camera
        camera_data = {}
        for header, result in pose_results:
            cam_uid = header.camera
            assert cam_uid in self._models
            timestamp = header.timestamp
            landmarks, _ = result
            camera_data.setdefault(cam_uid, []).append(
                (header, timestamp, landmarks))

        # Extract and process in batches
        msg_arr = []
        for cam_uid, arr in camera_data.items():

            # Stack into batches
            header_arr, ts_arr, landmarks = zip(*arr)
            ts_arr = np.stack(ts_arr, 0)
            landmarks = np.stack(landmarks, 0)

            # For each matching gesture model...
            msg_arr += self._exec_camera_models(
                cam_uid,
                header_arr=header_arr,
                timestamp=ts_arr,
                pose_landmarks=landmarks,
                # face_blendshapes=None,
                # face_transforms=None,
                )

        return msg_arr

    @torch.inference_mode()
    def __call__(self, input_arr):
        """
        Process the given face/pose results and send all final inference
        messages over the given socket.
        """
        assert isinstance(input_arr, (list, tuple))

        # Drop inputs for which there are no camera models
        input_arr = [x for x in input_arr if x[0].camera in self._models]

        output_arr = []

        # Extract and process face results
        face_results = [x for x in input_arr if x[0].is_face_result]
        if face_results:
            output_arr += self._get_gestures_from_face_results(face_results)

        # Extract and process pose results
        pose_results = [x for x in input_arr if x[0].is_pose_result]
        if pose_results:
            output_arr += self._get_gestures_from_pose_results(pose_results)

        return output_arr


DEFAULT_ACT_TIME = 0.15  # seconds
DEFAULT_ACT_THRESH = 0.5  # in range [0, 1]
DEFAULT_EWMA_ALPHA = 0.9  # in range [0, 1]
DEFAULT_SHADOW = 0.4  # seconds


class GestureAccumulator:

    def __init__(
            self,
            act_time=DEFAULT_ACT_TIME,
            act_thresh=DEFAULT_ACT_THRESH,
            ewma_alpha=DEFAULT_EWMA_ALPHA,
            ):
        self._act_time = act_time
        self._act_thresh = act_thresh
        self._ewma = EWMA(ewma_alpha)
        self._prev_t = 0
        self._value = 0

    def __call__(self, t, signal):

        signal = self._ewma(signal)

        if self._prev_t > 0:
            dt = t - self._prev_t
        else:
            dt = 0

        inc = dt / self._act_time

        if signal >= self._act_thresh:
            self._value = min(1, self._value + inc)
        else:
            self._value = max(0, self._value - inc)

        self._prev_t = t

        return float(self._value)

    def reset(self):
        self._value = 0


EITHER_HEAD_TILT_MESSAGE_TYPES = {g.value for g in HEAD_TILT_EITHER_DEPENDS}
EITHER_BLINK_MESSAGE_TYPES = {g.value for g in BLINK_EITHER_DEPENDS}


class RawGestureAggregator:

    """
    Very simple gesture aggregator for discretizing and resolving
    gestures from multiple cameras.

    Ideally, there is only one gesture per camera. But in the event that
    multiple cameras are producing the same gesture signal, we simply perform
    the equivalent of a logical OR operation on their accumulated values.

    """

    # INACTIVE = GestureState.INACTIVE.value
    # ACTIVE = GestureState.ACTIVE.value

    def __init__(self, shadow=DEFAULT_SHADOW):
        self._shadow = shadow
        self._act_times = {gest.value: 0 for gest in Gesture}
        self._prev_msgs = {gest.value: None for gest in Gesture}
        self._accum = {}

    def _get_accum(self, cam_uid, type_):
        key = (cam_uid, type_)
        accum = self._accum.get(key, None)
        if not accum:
            accum = GestureAccumulator()
            self._accum[key] = accum
        return accum

    def __call__(self, raw_gest):

        cam_uid = raw_gest.camera
        type_ = raw_gest.type
        accum = self._get_accum(cam_uid, type_)

        t = raw_gest.timestamp / 1000
        value = accum(t, raw_gest.signal)

        prev_msg = self._prev_msgs[type_]

        if value >= 1:
            # Gesture is currently activated by one of the cameras
            self._act_times[type_] = t
            state = GestureState.ACTIVE.value
            return_msg = (not prev_msg) or state != prev_msg.state

        elif t <= self._act_times[type_] + self._shadow:
            # Signal is inactive but we're still within the shadow
            # state = GestureState.ACTIVE.value
            return_msg = False

        else:
            state = GestureState.INACTIVE.value
            return_msg = prev_msg and state != prev_msg.state

        if not return_msg:
            return None

        msg = DiscreteGesture(
            timestamp=raw_gest.timestamp,
            type=type_,
            state=state,
            )
        self._prev_msgs[type_] = msg

        return msg

    @staticmethod
    def try_create_either_message(msg):

        new_msg = None

        if msg.type in EITHER_HEAD_TILT_MESSAGE_TYPES:
            new_msg = DiscreteGesture(*msg)  # copy
            new_msg.type = Gesture.HEAD_TILT_EITHER.value

        elif msg.type in EITHER_BLINK_MESSAGE_TYPES:
            new_msg = DiscreteGesture(*msg)  # copy
            new_msg.type = Gesture.BLINK_EITHER.value

        return new_msg
