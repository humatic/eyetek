import logging
import numpy as np
import os
import rich  # noqa: F401
import torch

from enum import Enum
from os import PathLike

from ..data_loader import RawData, load_raw_data
from ..model.run_data import sync_ts, align_timestamps


logger = logging.getLogger(__name__)


def get_period(info: dict):
    settings = info['extra']['settings']
    period = settings['gest_dur'] + settings['pause_dur']
    return period


def get_direction(info: dict):
    return info['extra']['settings']['mode']


def isolate_direction_axis(target, direction):
    if direction in ('up', 'down'):
        target = target[:, [1]]  # keep ndim
    elif direction in ('left', 'right'):
        target = target[:, [0]]  # keep ndim
    else:
        raise ValueError(f'Unexpected direction: {direction}')
    return target


def get_activation_target(raw_data: RawData):

    # Activation derived from target position
    targ = raw_data.data['targets']['target_coord']

    # Use "direction" info to pull out relevant axis
    info = raw_data.data['meta']
    direction = get_direction(info)
    targ = isolate_direction_axis(targ, direction)

    # Flip movement sign
    if direction in ('up', 'left'):
        targ = -targ

    # Scale to [0, 1]
    targ = (targ - targ.min()) / (targ.max() - targ.min())

    return targ


def get_velocity_target(raw_data: RawData):

    # Target velocity arr
    targ = raw_data.data['targets']['target_vel']

    # Use "direction" info to pull out relevant axis
    info = raw_data.data['meta']
    direction = get_direction(info)
    targ = isolate_direction_axis(targ, direction)

    # Scale velocity to be bounded in [-1, 1]
    c = np.max(np.abs(targ))
    if c != 0:
        targ = targ / c

    return targ


def normalize_L2(x, eps=1e-8):
    assert x.ndim == 2
    mean = np.mean(x, 0, keepdims=True)
    std = np.std(x, 0, keepdims=True)
    x = (x - mean) / np.maximum(std, eps)
    return x, mean, std


def normalize_L1(x, eps=1e-8):
    assert x.ndim == 2
    x = x - np.median(x, 0)
    s = np.abs(x).max(0)
    x /= np.maximum(s, eps)
    return x


def find_phase_shift(arr1, arr2, limit):

    best_i = None  # index
    best_e = 0     # energy
    for i in range(limit):
    
        # +i
        x = arr1[i:]
        y = arr2[:len(arr2)-i]
        e = (x * y).sum()
        if e > best_e:
            best_i = i
            best_e = e
    
        # -i
        x = arr1[:len(arr1)-i]
        y = arr2[i:]
        e = (x * y).sum()
        if e > best_e:
            best_i = -i
            best_e = e
        
    return best_i, float(best_e)


def estimate_fps(ts: np.ndarray):
    return float(1000 / np.median(np.diff(ts)))


def get_frames_per_period(ts: np.ndarray, info: dict):
    period = get_period(info)
    fps = estimate_fps(ts)
    return fps * period


def get_energy(x):
    assert x.ndim == 2
    energy = np.sqrt(np.mean(x ** 2, axis=1))  # RMS over channels
    return energy


def apply_phase_shift(X, k):
    Y = np.zeros_like(X)
    n = len(Y)
    Y[max(0, k):n+k] = X[max(0, -k):n-k]
    return Y


def align_phase(ts, sig, targ, info):
    """
    Both signal and targets expected to be normalized.
    """

    # Get 1D energy array for targets. Note that this works fine
    # for linear "back and forth" motion but may not work for
    # constant circular motion.
    targ_energy = get_energy(targ)

    # Get 1D energy array for signal
    sig_energy = get_energy(sig)

    # Find optimal phase shift
    limit = int(get_frames_per_period(ts, info) / 2)  # phase shift limit hint
    shift, _ = find_phase_shift(sig_energy, targ_energy, limit)

    return shift


def get_camera_data(raw_data: RawData, cam_uid=None):
    cameras = raw_data.data['cameras']
    if len(cameras) == 0:
        raise ValueError('No camera data available')
    if cam_uid:
        try:
            cam_data = cameras[cam_uid]
        except KeyError:
            raise KeyError(f'Camera UID not found: {cam_uid}')
    else:
        if len(cameras) > 1:
            raise ValueError(
                'Data from more than one camera available; '
                'must provide camera UID')
        cam_uid, cam_data = next(iter(cameras.items()))
    return cam_uid, cam_data


class BaseExtractInput:
    """Share signal preprocessing between recordings and live inference.

    ``extract_recording`` (also ``__call__`` for compatibility) returns
    aligned ``(timestamps, signals, targets)`` for training. ``extract_live``
    returns a NumPy array shaped ``(samples, channels)``, or None when a
    required stream is absent. A single live frame has one sample.

    Subclasses implement ``extract_live`` and adapt recording streams in
    ``extract_signal`` by calling that same method. Target alignment and
    phase correction belong only to the recording path.
    """

    def __init__(self, cam_uid: str | None = None):
        self._cam_uid = cam_uid

    def _validate_raw_data(self, raw_data):

        # Validate RawData object
        if isinstance(raw_data, RawData):
            pass
        elif isinstance(raw_data, (str, PathLike)):
            raw_data = load_raw_data(os.fspath(raw_data))[0]
            assert isinstance(raw_data, RawData)
        else:
            raise TypeError("Invalid raw data path or object")

        return raw_data

    def __call__(self, raw_data: str | PathLike[str] | RawData):
        """Keep existing training callers using ``extractor(path)`` working."""
        return self.extract_recording(raw_data)

    def extract_recording(self, raw_data: str | PathLike[str] | RawData):
        """Load a recording and align its signals with training targets."""

        # Extract data stream from single camera
        raw_data = self._validate_raw_data(raw_data)
        info = raw_data.data["meta"]
        cam_uid, cam_data = get_camera_data(raw_data, cam_uid=self._cam_uid)

        # Target data
        _targets = raw_data.data["targets"]
        targ_ts = sync_ts(_targets["target_ts"], _targets["target_ts_recv"])
        targ_vel = _targets["target_vel"]
        targ = self.extract_target(raw_data)

        # Extract inputs from landmark data
        input_ts, input_sig = self.extract_signal(cam_data)

        # Find data indices that align targets with signal such
        # all data shares a common set of timestamps
        targ_idx, input_idx = align_timestamps(targ_ts, input_ts)
        targ_ts = targ_ts[targ_idx]
        targ_vel = targ_vel[targ_idx]
        targ = targ[targ_idx]
        ts = input_ts[input_idx]
        sig = input_sig[input_idx]

        # Find the optimal phase offset that aligns the "energy" of the
        # targets with that of the raw signal. This should remove some of
        # the unwanted influence of reaction time on the recordings.
        shift = self.align_phase(ts, sig, targ, info)

        # Apply shift to targets
        targ = apply_phase_shift(targ, shift)
        targ_vel = apply_phase_shift(targ_vel, shift)

        # Remove initial "silence" in target stream.
        # Use velocity since silence corresponds to zero target movement.
        j = np.argwhere(np.abs(targ_vel).sum(1) > 1e-6)[0][0]
        ts = ts[j:]
        sig = sig[j:]
        targ = targ[j:]

        return ts, sig, targ

    def align_phase(self, ts, sig, targ, info):
        sig_norm = normalize_L1(sig)
        targ_norm = normalize_L1(targ)
        return align_phase(ts, sig_norm, targ_norm, info)

    def extract_target(self, raw_data, use_velocity=False):
        if use_velocity:
            targ = get_velocity_target(raw_data)
        else:
            targ = get_activation_target(raw_data)
        return targ

    def extract_signal(self, cam_data):
        """Return recording timestamps and signals using live preprocessing."""
        raise NotImplementedError

    def extract_live(
        self,
        pose_landmarks=None,
        face_blendshapes=None,
        face_transforms=None,
        timestamp=None,
    ) -> np.ndarray | None:
        """Extract live features without targets or recording alignment.

        Inputs may be NumPy arrays or torch tensors. Accept a single frame
        or a batch; return None only when a required input is missing.
        Timestamp is available for subclasses that need temporal features.
        """
        raise NotImplementedError

    @staticmethod
    def as_numpy(values) -> np.ndarray:
        """Detach tensor inputs before shared NumPy signal preprocessing."""
        if isinstance(values, torch.Tensor):
            values = values.detach().cpu().numpy()
        return np.asarray(values)


class ExtractShoulderInput(BaseExtractInput):
    """Shoulder coordinates relative to body and face anchors."""

    def extract_signal(self, cam_data):
        # Training and inference must use identical channel order and signs.
        signals = self.extract_live(
            pose_landmarks=cam_data["pose_landmarks"],
            timestamp=cam_data["pose_ts"],
        )
        return cam_data["pose_ts"], signals

    def extract_live(
        self,
        pose_landmarks=None,
        face_blendshapes=None,
        face_transforms=None,
        timestamp=None,
    ) -> np.ndarray | None:
        if pose_landmarks is None:
            return None

        # Add a batch axis for live frames; preserve it for recorded streams.
        landmarks = self.as_numpy(pose_landmarks)
        if landmarks.ndim == 2:
            landmarks = landmarks[None, ...]
        if (
            landmarks.ndim != 3
            or landmarks.shape[1] < 13
            or landmarks.shape[2] != 3
        ):
            raise ValueError(
                "pose_landmarks must have shape (landmarks, 3) or "
                "(samples, landmarks, 3), with at least 13 landmarks"
            )

        # Relative positions remove global translation while retaining each
        # shoulder's movement against both the body and face reference points
        shoulders = landmarks[:, [11, 12]]  # left, right shoulder
        face_anchor = landmarks[:, [0, 9, 10]].mean(axis=1, keepdims=True)
        body_relative = shoulders[:, 0] - shoulders[:, 1]
        face_relative = (shoulders - face_anchor).reshape(-1, 6)
        signals = np.concatenate([body_relative, face_relative], axis=1)

        return signals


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


EXTRACTOR_CLASSES = {
    Gesture.SHOULDER_UP_LEFT: ExtractShoulderInput,
    Gesture.SHOULDER_UP_RIGHT: ExtractShoulderInput,
    Gesture.SHOULDER_UP_BOTH: ExtractShoulderInput,
    }


def get_extractor(gesture, **kwargs):
    if isinstance(gesture, str):
        gesture = Gesture[gesture]
    return EXTRACTOR_CLASSES[gesture](**kwargs)
