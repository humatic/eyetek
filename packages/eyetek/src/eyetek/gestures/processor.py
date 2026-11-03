import logging
import numpy as np
import rich  # noqa: F401
import torch

from ..messages import RawGesture, DiscreteGesture
from ..utils import EWMA
from .data import get_group_extractor
from .model import load_gesture_models, load_latest_gesture_models
from .types import Gesture, GestureState, as_gesture


logger = logging.getLogger(__name__)


__all__ = [
    "GestureProcessor",
    "RawGestureAggregator",
]


class GestureProcessor:
    """Run each camera's gesture model on live landmark results.

    Each model's groups run on their own landmark stream (face or pose).
    Reports a RawGesture per frame for each trained gesture, and for each
    combined gesture with a trained component, optionally limited to
    ``gestures``. A group runs whole even when only some of its gestures
    are reported, since its gestures compete with one another.
    """

    def __init__(self, model_paths=None, gestures=None):
        self._gestures = {as_gesture(x) for x in (gestures or [])}
        self._model_paths = model_paths
        self._cameras = {}  # lazy load

    def initialize(self):

        if self._model_paths:
            models = load_gesture_models(self._model_paths)
        else:
            models = load_latest_gesture_models()

        self._cameras = {}
        reported = set()
        for cam_uid, (model, _data) in models.items():
            device = next(model.parameters()).device
            groups = []
            for group in model.trained_groups():
                outputs = [
                    g
                    for g in model.output_gestures(group)
                    if not self._gestures or g in self._gestures
                ]
                if not outputs:
                    continue
                logger.debug(
                    "Running %s gestures for camera %s: %s",
                    group.name,
                    cam_uid,
                    ", ".join(g.name for g in outputs),
                )
                extractor = get_group_extractor(group, cam_uid=cam_uid)
                groups.append((group, extractor, outputs))
                reported.update(outputs)
            if groups:
                self._cameras[cam_uid] = (model, device, groups)

        if not self._cameras:
            logger.warning("Zero gesture models loaded")
        missing = self._gestures - reported
        if missing:
            logger.warning(
                "No trained gesture model for: %s",
                ", ".join(sorted(g.name for g in missing)),
            )

    def _exec_camera_models(self, cam_uid, source, header_arr, **kwargs):

        model, device, groups = self._cameras[cam_uid]
        msg_arr = []
        for group, extractor, outputs in groups:
            if group.source != source:
                continue
            signals = extractor.extract_live(**kwargs)
            if signals is None:
                continue
            signals = torch.from_numpy(signals).to(device)
            assert signals.dtype == torch.float32
            probs = model.gesture_probs(group, signals)  # in [0, 1]

            for gesture in outputs:
                output = probs[gesture].tolist()  # also moved to cpu
                assert len(header_arr) == len(output)
                msg_arr += [
                    RawGesture(
                        camera=cam_uid,
                        timestamp=h.timestamp,
                        type=gesture.value,
                        signal=x,
                        variance=0.0,  # model doesn't estimate variance
                    )
                    for h, x in zip(header_arr, output)
                ]

        return msg_arr

    def _get_gestures_from_face_results(self, face_results):

        # Sort results by camera
        camera_data = {}
        for header, result in face_results:
            cam_uid = header.camera
            assert cam_uid in self._cameras
            timestamp = header.timestamp
            _, blendshapes, transforms = result
            camera_data.setdefault(cam_uid, []).append(
                (header, timestamp, blendshapes, transforms)
            )

        # Extract and process in batches
        msg_arr = []
        for cam_uid, arr in camera_data.items():
            # Stack into batches
            header_arr, ts_arr, blendshapes, transforms = zip(*arr)
            ts_arr = np.stack(ts_arr, 0)
            blendshapes = np.stack(blendshapes, 0)
            transforms = np.stack(transforms, 0)

            # For each of the camera's face gesture groups...
            msg_arr += self._exec_camera_models(
                cam_uid,
                "face",
                header_arr=header_arr,
                timestamp=ts_arr,
                face_blendshapes=blendshapes,
                face_transforms=transforms,
            )

        return msg_arr

    def _get_gestures_from_pose_results(self, pose_results):

        # Sort results by camera
        camera_data = {}
        for header, result in pose_results:
            cam_uid = header.camera
            assert cam_uid in self._cameras
            timestamp = header.timestamp
            landmarks, _ = result
            camera_data.setdefault(cam_uid, []).append(
                (header, timestamp, landmarks)
            )

        # Extract and process in batches
        msg_arr = []
        for cam_uid, arr in camera_data.items():
            # Stack into batches
            header_arr, ts_arr, landmarks = zip(*arr)
            ts_arr = np.stack(ts_arr, 0)
            landmarks = np.stack(landmarks, 0)

            # For each of the camera's pose gesture groups...
            msg_arr += self._exec_camera_models(
                cam_uid,
                "pose",
                header_arr=header_arr,
                timestamp=ts_arr,
                pose_landmarks=landmarks,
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
        input_arr = [x for x in input_arr if x[0].camera in self._cameras]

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

# A camera's signals for a gesture stop counting this long after the last
# one arrived (e.g. no face in view). As long as the shadow, so that losing
# the face ends a gesture about as soon as letting go of it does; and 12
# frames at the 30 per second asked of cameras, so that frames that come
# late, or are skipped while the computer is busy, don't end it.
DEFAULT_STALE_AFTER = 0.4  # seconds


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


class RawGestureAggregator:
    """
    Very simple gesture aggregator for discretizing and resolving
    gestures from multiple cameras.

    Ideally, there is only one gesture per camera. But in the event that
    multiple cameras are producing the same gesture signal, we simply perform
    the equivalent of a logical OR operation on their accumulated values.

    A camera whose signals for a gesture stop arriving (e.g. no face in
    view) stops counting after `stale_after` seconds, and starts over when
    they're back. With no camera left, idle() ends the gesture if active.

    """

    # INACTIVE = GestureState.INACTIVE.value
    # ACTIVE = GestureState.ACTIVE.value

    def __init__(self, shadow=DEFAULT_SHADOW, stale_after=DEFAULT_STALE_AFTER):
        self._shadow = shadow
        self._stale_after = stale_after
        self._act_times = {gest.value: 0 for gest in Gesture}
        self._prev_msgs = {gest.value: None for gest in Gesture}
        self._accum = {}
        self._seen = {}  # when each accumulator's last signal arrived (ms)
        self._oldest = 0  # the oldest of those, as of the last idle() (ms)

    def _get_accum(self, cam_uid, type_):
        key = (cam_uid, type_)
        accum = self._accum.get(key, None)
        if not accum:
            accum = GestureAccumulator()
            self._accum[key] = accum
        return accum

    def __call__(self, raw_gest, now=None):
        """
        A DiscreteGesture message if the RawGesture changes the gesture's
        state, else None. `now` is when it arrived (ms), by default its
        timestamp: `stale_after` counts from arrival, so that the pipeline's
        latency doesn't shorten it.
        """

        cam_uid = raw_gest.camera
        type_ = raw_gest.type
        accum = self._get_accum(cam_uid, type_)
        if now is None:
            now = raw_gest.timestamp
        self._seen[(cam_uid, type_)] = now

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

    def idle(self, now):
        """
        INACTIVE messages for the active gestures whose signals have stopped
        arriving from every camera (e.g. no face in view), once each. `now`
        is on the same clock as the arrival times.
        """

        # Signals only arrive later, so none is stale while the oldest isn't
        # (unless the clock went back)
        stale_ms = self._stale_after * 1000
        if 0 <= now - self._oldest <= stale_ms:
            return []

        # Drop the cameras' accumulators whose signals stopped
        stale = [k for k, seen in self._seen.items() if now - seen > stale_ms]
        for key in stale:
            del self._accum[key]
            del self._seen[key]
        self._oldest = min(self._seen.values(), default=now)

        # End the gestures that no camera reports anymore
        reporting = {type_ for _, type_ in self._accum}
        return self._end({type_ for _, type_ in stale} - reporting, now)

    def end_all(self, now):
        """INACTIVE messages for all the active gestures (e.g. on stopping)."""
        return self._end(self._prev_msgs, now)

    def _end(self, types, now):
        """INACTIVE messages for those of the gestures that are active."""
        msg_arr = []
        for type_ in sorted(types):
            prev_msg = self._prev_msgs[type_]
            if not prev_msg or prev_msg.state != GestureState.ACTIVE.value:
                continue
            msg = DiscreteGesture(
                timestamp=now,
                type=type_,
                state=GestureState.INACTIVE.value,
            )
            self._prev_msgs[type_] = msg
            msg_arr.append(msg)
        return msg_arr
