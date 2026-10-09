import logging
import numpy as np
import os
import rich  # noqa: F401
import torch

from os import PathLike

from ..data_loader import RawData, load_raw_data
from ..model.run_data import sync_ts, align_timestamps
from .types import Gesture


logger = logging.getLogger(__name__)


__all__ = [
    "EXTRACTOR_CLASSES",
    "BaseExtractInput",
    "get_camera_data",
    "get_extractor",
    ]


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


def hampel_filter(x, half_window, n_sigmas=3.0):
    """
    Replace short spikes with the local median (Hampel identifier).

    A sample is an outlier when it deviates from the median of its
    ``2 * half_window + 1`` neighbors by more than ``n_sigmas`` local robust
    standard deviations (scaled MAD). Features lasting longer than about
    ``half_window`` samples move the median with them and are left intact;
    shorter spikes are replaced. Returns the filtered signal and outlier mask.
    """
    assert x.ndim == 2
    if half_window < 1:
        return x, np.zeros(x.shape, dtype=bool)

    # Rolling windows along time, with edge padding to keep the length
    padded = np.pad(x, ((half_window, half_window), (0, 0)), mode='edge')
    windows = np.lib.stride_tricks.sliding_window_view(
        padded, 2 * half_window + 1, axis=0)  # (time, channels, window)
    median = np.median(windows, axis=-1)
    mad = 1.4826 * np.median(np.abs(windows - median[..., None]), axis=-1)

    # In flat regions MAD is near zero, so sensor noise is also replaced by
    # the local median; that is harmless smoothing
    outliers = np.abs(x - median) > n_sigmas * mad
    return np.where(outliers, median, x), outliers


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


def as_numpy(values) -> np.ndarray:
    """Detach tensor inputs before shared NumPy signal preprocessing."""
    if isinstance(values, torch.Tensor):
        values = values.detach().cpu().numpy()
    values = np.asarray(values)
    return values


def validate_face_blendshapes(x):
    x = as_numpy(x)
    if x.ndim != 2 or x.shape[1:] != (52,):
        raise ValueError(f"Invalid face_blendshapes shape: {x.shape}")
    return x


def validate_face_transforms(x):
    x = as_numpy(x)
    if x.ndim != 3 or x.shape[1:] != (4, 4):
        raise ValueError(f"Invalid face_transforms shape: {x.shape}")
    return x


def validate_pose_landmarks(x):
    x = as_numpy(x)
    if x.ndim != 3 or x.shape[1:] != (33, 3):
        raise ValueError(f"Invalid pose_landmarks shape: {x.shape}")
    return x


class BaseExtractInput:
    """Share signal preprocessing between recordings and live inference.

    ``extract_recording`` (also ``__call__`` for compatibility) returns
    aligned ``(timestamps, signals, targets)`` for training. ``extract_live``
    returns a NumPy array shaped ``(samples, channels)``, or None when a
    required stream is absent. A single live frame has one sample.

    Subclasses implement ``extract_live`` and adapt recording streams in
    ``extract_from_cam_data`` by calling that same method. Target alignment and
    phase correction belong only to the recording path.

    Recorded signals are despiked with :func:`hampel_filter` before alignment
    and training. ``despike_seconds`` is the filter's half-window: spikes
    shorter than about this are removed. Set it to None to disable.
    """

    despike_seconds: float | None = 0.2
    despike_sigmas: float = 3.0

    def __init__(self, cam_uid: str | None = None):
        self._cam_uid = cam_uid

    def despike(self, ts, sig):
        """Remove short outlier spikes from a recorded signal (training only)."""
        if not self.despike_seconds:
            return sig
        half_window = int(round(self.despike_seconds * estimate_fps(ts)))
        return hampel_filter(sig, half_window, self.despike_sigmas)[0]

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
        input_ts, input_sig = self.extract_from_cam_data(cam_data)
        assert len(input_ts) == len(input_sig)
        assert input_ts.ndim == 1
        assert input_sig.ndim == 2

        # Remove tracking glitches before they skew phase alignment or the
        # model's input scaling. Live inference sees raw signals.
        input_sig = self.despike(input_ts, input_sig)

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

    def extract_from_cam_data(self, cam_data):
        """Return recording timestamps and signals using live preprocessing."""
        raise NotImplementedError

    def extract_live(
        self,
        face_blendshapes=None,
        face_transforms=None,
        pose_landmarks=None,
        timestamp=None,
    ):
        raise NotImplementedError


class BaseExtractFaceInput(BaseExtractInput):

    def extract_from_cam_data(self, cam_data):
        ts_arr = cam_data["face_ts"]
        signals = self.extract_live(
            face_blendshapes=cam_data["face_blendshapes"],
            face_transforms=cam_data["face_transforms"],
            timestamp=ts_arr,
            )
        return ts_arr, signals


class BaseExtractPoseInput(BaseExtractInput):

    def extract_from_cam_data(self, cam_data):
        ts_arr = cam_data["pose_ts"]
        signals = self.extract_live(
            pose_landmarks=cam_data["pose_landmarks"],
            timestamp=ts_arr,
            )
        return ts_arr, signals


class ExtractShoulderInput(BaseExtractPoseInput):
    """Shoulder coordinates relative to body and face anchors."""

    def extract_live(self, pose_landmarks=None, **kwargs):

        if pose_landmarks is None:
            return None

        landmarks = validate_pose_landmarks(pose_landmarks)

        # Relative positions remove global translation while retaining each
        # shoulder's movement against both the body and face reference points
        shoulders = landmarks[:, [11, 12]]  # left, right shoulder
        face_anchor = landmarks[:, [0, 9, 10]].mean(axis=1, keepdims=True)
        body_relative = shoulders[:, 0] - shoulders[:, 1]
        face_relative = (shoulders - face_anchor).reshape(-1, 6)
        signals = np.concatenate([body_relative, face_relative], axis=1)

        return signals


class ExtractHeadTiltInput(BaseExtractFaceInput):

    def extract_live(self, face_transforms=None, **kwargs):
        if face_transforms is None:
            return None
        T = validate_face_transforms(face_transforms)

        # Tilt towards sholders
        roll = np.arctan2(T[:, 1, 0], T[:, 0, 0])
        signals = roll[:, None]

        return signals


class ExtractHeadTurnInput(BaseExtractFaceInput):

    def extract_live(self, face_transforms=None, **kwargs):
        if face_transforms is None:
            return None
        T = validate_face_transforms(face_transforms)

        # Turn left/right
        yaw = np.arctan2(
            -T[:, 2, 0],
            np.sqrt(T[:, 2, 1]**2 + T[:, 2, 2]**2))
        signals = yaw[:, None]

        return signals


class ExtractHeadNodInput(BaseExtractFaceInput):

    def extract_live(self, face_transforms=None, **kwargs):
        if face_transforms is None:
            return None
        T = validate_face_transforms(face_transforms)

        # Look up/down
        pitch = np.arctan2(T[:, 2, 1], T[:, 2, 2])
        signals = pitch[:, None]

        return signals


class ExtractPuckerInput(BaseExtractFaceInput):

    def extract_live(self, face_blendshapes=None, **kwargs):
        if face_blendshapes is None:
            return None
        blendshapes = validate_face_blendshapes(face_blendshapes)
        return self.get_blendshapes_signals(blendshapes)

    def get_blendshapes_signals(self, blendshapes):
        return blendshapes[:, [38]]


class ExtractBrowsInput(ExtractPuckerInput):

    def get_blendshapes_signals(self, blendshapes):
        return blendshapes[:, [1, 2, 3, 4, 5]]


class ExtractBlinkInput(ExtractPuckerInput):

    def get_blendshapes_signals(self, blendshapes):
        signals = blendshapes[:, [9, 10]]
        diff = signals[:, [0]] - signals[:, [1]]
        signals = np.concatenate([signals, diff], axis=1)
        return signals


class ExtractSmileInput(ExtractPuckerInput):

    def get_blendshapes_signals(self, blendshapes):
        return blendshapes[:, [44, 45]]


EXTRACTOR_CLASSES = {
    Gesture.SHOULDER_UP_LEFT: ExtractShoulderInput,
    Gesture.SHOULDER_UP_RIGHT: ExtractShoulderInput,
    Gesture.SHOULDER_UP_BOTH: ExtractShoulderInput,
    Gesture.HEAD_TILT_LEFT: ExtractHeadTiltInput,
    Gesture.HEAD_TILT_RIGHT: ExtractHeadTiltInput,
    # Gesture.HEAD_TILT_EITHER: ,
    Gesture.HEAD_TURN_LEFT: ExtractHeadTurnInput,
    Gesture.HEAD_TURN_RIGHT: ExtractHeadTurnInput,
    Gesture.HEAD_NOD_UP: ExtractHeadNodInput,
    Gesture.HEAD_NOD_DOWN: ExtractHeadNodInput,
    Gesture.BROWS_UP: ExtractBrowsInput,
    Gesture.BROWS_DOWN: ExtractBrowsInput,
    Gesture.BLINK_LEFT: ExtractBlinkInput,
    Gesture.BLINK_RIGHT: ExtractBlinkInput,
    # Gesture.BLINK_EITHER: ,
    Gesture.BLINK_BOTH: ExtractBlinkInput,
    Gesture.PUCKER: ExtractPuckerInput,
    Gesture.SMILE: ExtractSmileInput,
    Gesture.SMIRK_LEFT: ExtractSmileInput,
    Gesture.SMIRK_RIGHT: ExtractSmileInput,
    }


def get_extractor(gesture, cam_uid=None):
    if isinstance(gesture, str):
        gesture = Gesture[gesture]
    return EXTRACTOR_CLASSES[gesture](cam_uid=cam_uid)
