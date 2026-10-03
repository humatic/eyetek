import numpy as np
import rich  # noqa: F401

from collections import deque, namedtuple
from enum import Enum

from eyetek.common import get_now_ms


DEFAULT_WINDOW_SIZE = 7
DEFAULT_SHADOW = 300   # milliseconds
DEFAULT_MAX_TD = 1000  # milliseconds

DEFAULT_THRESHOLDS = {
    'SHOULDER_UP_LEFT': 0.03,
    'SHOULDER_UP_RIGHT': 0.03,
    'SHOULDER_UP_BOTH': 0.05,
    'HEAD_TILT_LEFT': 0.2,
    'HEAD_TILT_RIGHT': 0.2,
    'HEAD_TILT_EITHER': 0.2,
    'BROWS_UP': 0.7,
    'BROWS_DOWN': 1.75,
    'BLINK_LEFT': 0.22,
    'BLINK_RIGHT': 0.22,
    'BLINK_EITHER': 0.22,
    'BLINK_BOTH': 1.3,
    'PUCKER': 0.75,
    'SMILE': 1.6,
    'SMIRK_LEFT': 0.15,
    'SMIRK_RIGHT': 0.15,
}


class Gesture(Enum):

    SHOULDER_UP_LEFT = 1
    SHOULDER_UP_RIGHT = 2
    SHOULDER_UP_BOTH = 3
    HEAD_TILT_LEFT = 4
    HEAD_TILT_RIGHT = 5
    HEAD_TILT_EITHER = 6
    BROWS_UP = 7
    BROWS_DOWN = 8
    BLINK_LEFT = 9
    BLINK_RIGHT = 10
    BLINK_EITHER = 11
    BLINK_BOTH = 12
    PUCKER = 13
    SMILE = 14
    SMIRK_LEFT = 15
    SMIRK_RIGHT = 16


Signal = namedtuple('Signal', ['type', 'id'])


class SignalFilter:

    """
    Take an arbitrary time series of real values with a predefined upper bound,
    apply a kernel filter, and return discrete signals when bound is breached.
    """

    def __init__(
            self,
            gesture,
            threshold,
            window_size=None,
            shadow=None,
            max_td=None,
            ):
        self.gesture = gesture
        self.threshold = threshold
        self.shadow = DEFAULT_SHADOW if shadow is None else shadow
        self.max_td = DEFAULT_MAX_TD if max_td is None else max_td

        # Rolling window of most recent values
        size = window_size or DEFAULT_WINDOW_SIZE
        self.window = deque(maxlen=size)

        # Filter with a simple saw-tooth kernel
        kernel = np.linspace(0.01, 1, size)
        self.kernel = kernel / kernel.sum()

        # For tracking time of most recent input data
        self._data_time = 0

        # For tracking time of most recent activation
        self._act_time = 0

        # For tracking the most recent unique signal
        self._signal = None

    def __call__(self, value, ts):

        # Timestamp is in milliseconds

        # Clear window if too much time has elapsed since last input
        if ts - self._data_time > self.max_td:
            self.window.clear()
        self._data_time = ts

        # Append new data value to window and apply filter
        self.window.append(value)
        filt = sum(w*x for w, x in zip(self.kernel, self.window))
        # print(f'value={value:0.3f} | filter={filt:0.3f}')

        if filt >= self.threshold:
            if self._signal is None:
                self._signal = Signal(self.gesture, ts)
            self._act_time = ts

        elif ts <= self._act_time + self.shadow:
            # Signal is down but we're still within the shadow
            # assert self._signal is not None
            pass
        
        else:
            # Signal is completely down
            self._signal = None

        return self._signal


def get_signal_filter(gesture_name):
    # if gesture_name not in ['SMIRK_LEFT']:
    #     return lambda x: None
    gesture = Gesture[gesture_name]
    threshold = DEFAULT_THRESHOLDS[gesture_name]
    return SignalFilter(gesture, threshold)


class GestureProcessor:

    def __init__(self):

        self._f_shoulder_up_left = get_signal_filter('SHOULDER_UP_LEFT')
        self._f_shoulder_up_right = get_signal_filter('SHOULDER_UP_RIGHT')
        self._f_shoulder_up_both = get_signal_filter('SHOULDER_UP_BOTH')
        self._f_head_tilt_left = get_signal_filter('HEAD_TILT_LEFT')
        self._f_head_tilt_right = get_signal_filter('HEAD_TILT_RIGHT')
        self._f_head_tilt_either = get_signal_filter('HEAD_TILT_EITHER')
        self._f_brows_up = get_signal_filter('BROWS_UP')
        self._f_brows_down = get_signal_filter('BROWS_DOWN')
        self._f_blink_left = get_signal_filter('BLINK_LEFT')
        self._f_blink_right = get_signal_filter('BLINK_RIGHT')
        self._f_blink_either = get_signal_filter('BLINK_EITHER')
        self._f_blink_both = get_signal_filter('BLINK_BOTH')
        self._f_pucker = get_signal_filter('PUCKER')
        self._f_smile = get_signal_filter('SMILE')
        self._f_smile_left = get_signal_filter('SMIRK_LEFT')
        self._f_smile_right = get_signal_filter('SMIRK_RIGHT')

        # For tracking mean position of shoulders
        self._shoulder_alpha = 0.01
        self._shoulder_avg = None

    def __call__(
            self,
            pose_landmarks=None,
            face_blendshapes=None,
            face_transforms=None,
            timestamp=None,
            ):
        signals = []

        timestamp = timestamp or get_now_ms()

        if pose_landmarks is not None:
            signals += self.proc_pose_landmarks(pose_landmarks, timestamp)

        if face_blendshapes is not None:
            signals += self.proc_face_blendshapes(face_blendshapes, timestamp)

        if face_transforms is not None:
            signals += self.proc_face_transforms(face_transforms, timestamp)

        return signals

    def proc_pose_landmarks(self, landmarks, ts):

        # Left and right shoulder
        assert landmarks.ndim == 2 and landmarks.shape[1] == 3
        L, R = landmarks[11], landmarks[12]
        L = np.array([L[0], 1-L[1]])
        R = np.array([R[0], 1-R[1]])

        if self._shoulder_avg is None:
            L_avg = L
            R_avg = R
        else:
            L_avg, R_avg = self._shoulder_avg
            alpha = self._shoulder_alpha
            L_avg = alpha * L + (1 - alpha) * L_avg
            R_avg = alpha * R + (1 - alpha) * R_avg
        self._shoulder_avg = (L_avg, R_avg)

        # Extract movement away from mean along the y-axis
        L_diff = (L - L_avg)[1]
        R_diff = (R - R_avg)[1]
        # print('L=%0.3f | R=%0.3f' % (L_diff, R_diff))

        # TODO: Shoulders could be positioned or oriented such that their
        # dominant movement need not exist solely along the y-axis. Perhaps
        # we can make better use of the X and/or Z data with PCA or norms.
        # L_diff = np.linalg.norm(self.L_avg - L)
        # R_diff = np.linalg.norm(self.R_avg - R)

        signals = []

        signals.append(self._f_shoulder_up_left(L_diff - R_diff, ts))
        signals.append(self._f_shoulder_up_right(R_diff - L_diff, ts))
        signals.append(self._f_shoulder_up_both(L_diff + R_diff, ts))

        signals = list(filter(None, signals))  # remove None

        return signals

    def proc_face_transforms(self, transforms, ts):

        # Compute left/right head tilt
        theta = np.arctan2(transforms[1, 0], transforms[0, 0])
        # theta = np.rad2deg(theta)

        signals = []

        signals.append(self._f_head_tilt_left(-theta, ts))
        signals.append(self._f_head_tilt_right(theta, ts))
        signals.append(self._f_head_tilt_either(abs(theta), ts))

        signals = list(filter(None, signals))  # remove None

        return signals

    def proc_face_blendshapes(self, blendshapes, ts):

        # Extract individual probabilities
        dn_left = blendshapes[1]
        dn_right = blendshapes[2]
        inner_up = blendshapes[3]
        outer_up_left = blendshapes[4]
        outer_up_right = blendshapes[5]
        blink_left = blendshapes[9]
        blink_right = blendshapes[10]
        pucker = blendshapes[38]
        smile_left = blendshapes[44]
        smile_right = blendshapes[45]

        _blink_diff = blink_left - blink_right

        signals = []

        signals.append(self._f_brows_up(inner_up + outer_up_left + outer_up_right, ts))  # noqa: E501
        signals.append(self._f_brows_down(dn_left + dn_right, ts))
        signals.append(self._f_blink_left(_blink_diff, ts))
        signals.append(self._f_blink_right(-_blink_diff, ts))
        signals.append(self._f_blink_either(abs(_blink_diff), ts))
        signals.append(self._f_blink_both(blink_left + blink_right, ts))
        signals.append(self._f_pucker(pucker, ts))
        signals.append(self._f_smile(smile_left + smile_right, ts))
        signals.append(self._f_smile_left(smile_left - smile_right, ts))
        signals.append(self._f_smile_right(smile_right - smile_left, ts))

        signals = list(filter(None, signals))  # remove None

        return signals
