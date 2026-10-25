import json
import logging
import numpy as np
import os
import rich  # noqa: F401
import torch

from dataclasses import dataclass, field, replace
from os import PathLike

from eyetek.common import get_gesture_dir
from ..data_loader import META_FILE_NAME, RawData, load_raw_data
from ..model.run_data import sync_ts, align_timestamps
from .types import (
    Gesture,
    GESTURE_GROUPS,
    RECORDABLE_GESTURES,
    as_gesture,
    get_gesture_group,
    )


logger = logging.getLogger(__name__)


__all__ = [
    "EXTRACTOR_CLASSES",
    "GROUP_EXTRACTOR_PARTS",
    "BaseExtractInput",
    "GroupExtractInput",
    "GestureRecording",
    "find_gesture_recordings",
    "get_camera_data",
    "get_extractor",
    "get_group_extractor",
    "get_recording_gesture",
    "load_gesture_recording",
    "resolve_cam_uid",
    ]


# Target values above this mark a repetition of the gesture
REP_EPS = 1e-3


def get_settings(info: dict):
    return (info.get('extra') or {}).get('settings') or {}


def get_period(info: dict):
    settings = get_settings(info)
    period = settings['gest_dur'] + settings['pause_dur']
    return period


def get_min_pause(info: dict):
    """Shortest pause between repetitions (pauses may be randomized)."""
    settings = get_settings(info)
    return settings['pause_dur'] * (1 - settings.get('pause_jitter', 0))


def get_direction(info: dict):
    return get_settings(info)['mode']


def get_recording_gesture(info: dict):
    """Name of the gesture a calibration recording was made for (or None)."""
    return get_settings(info).get('gesture_type')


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

    return shift or 0


def find_reps(target, eps=REP_EPS):
    """(start, stop) index pairs of each run where the 1D target is active."""
    active = np.concatenate([[0], (target > eps).astype(np.int8), [0]])
    edges = np.diff(active)
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def align_reps(sig_energy, target, limit):
    """
    Shift each repetition's target pulse by up to ``limit`` samples to best
    match the signal energy. Reaction time varies from one repetition to the
    next, which a single shift for the whole recording can't follow.
    """
    n = len(target)
    aligned = np.zeros_like(target)
    for start, stop in find_reps(target):
        pulse = target[start:stop]
        best_k, best_e = 0, -np.inf
        for k in range(-limit, limit + 1):
            if start + k < 0 or stop + k > n:
                continue
            e = float((sig_energy[start+k:stop+k] * pulse).sum())
            # Ties (e.g. a flat signal) prefer the smallest shift
            if e > best_e or (e == best_e and abs(k) < abs(best_k)):
                best_k, best_e = k, e
        span = slice(start + best_k, stop + best_k)
        aligned[span] = np.maximum(aligned[span], pulse)
    return aligned


def dilate(mask, n):
    """Grow the True runs of a 1D boolean mask by ``n`` samples each way."""
    if n < 1:
        return mask
    kernel = np.ones(2 * n + 1)
    return np.convolve(mask.astype(float), kernel, mode='same') > 0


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


def as_raw_data(raw_data) -> RawData:
    """Load a recording path, or pass a RawData object through."""
    if isinstance(raw_data, RawData):
        return raw_data
    if isinstance(raw_data, (str, PathLike)):
        path = os.path.expanduser(os.fspath(raw_data))
        raw_data = load_raw_data(path)[0]
        assert isinstance(raw_data, RawData)
        return raw_data
    raise TypeError("Invalid raw data path or object")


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

    ``extract_live`` returns a NumPy array shaped ``(samples, channels)``, or
    None when a required stream is absent. A single live frame has one
    sample. ``extract_from_cam_data`` adapts a recording's streams by calling
    that same method, returning ``(timestamps, signals)``.

    Recorded signals are despiked with :func:`hampel_filter` for phase
    alignment and, within gesture windows, for training (see
    :func:`load_gesture_recording`). ``despike_seconds`` is the filter's
    half-window: spikes shorter than about this are removed. Set it to None
    to disable.
    """

    despike_seconds: float | None = 0.2
    despike_sigmas: float = 3.0

    def __init__(self, cam_uid: str | None = None):
        self._cam_uid = cam_uid

    def despike_half_window(self, ts):
        """The despiking half-window in samples (0 when disabled)."""
        if not self.despike_seconds:
            return 0
        return int(round(self.despike_seconds * estimate_fps(ts)))

    def despike(self, ts, sig):
        """Remove short outlier spikes from a recorded signal (training only)."""
        half_window = self.despike_half_window(ts)
        return hampel_filter(sig, half_window, self.despike_sigmas)[0]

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


class ExtractSmirkInput(ExtractPuckerInput):
    """Both mouth corners plus their difference, to tell smirks from smiles."""

    def get_blendshapes_signals(self, blendshapes):
        signals = blendshapes[:, [44, 45]]
        diff = signals[:, [0]] - signals[:, [1]]
        signals = np.concatenate([signals, diff], axis=1)
        return signals


# Each gesture's own channels: used to align a recording's targets with the
# user's movement
EXTRACTOR_CLASSES = {
    Gesture.SHOULDER_UP_LEFT: ExtractShoulderInput,
    Gesture.SHOULDER_UP_RIGHT: ExtractShoulderInput,
    Gesture.SHOULDER_UP_BOTH: ExtractShoulderInput,
    Gesture.HEAD_TILT_LEFT: ExtractHeadTiltInput,
    Gesture.HEAD_TILT_RIGHT: ExtractHeadTiltInput,
    Gesture.HEAD_TURN_LEFT: ExtractHeadTurnInput,
    Gesture.HEAD_TURN_RIGHT: ExtractHeadTurnInput,
    Gesture.HEAD_NOD_UP: ExtractHeadNodInput,
    Gesture.HEAD_NOD_DOWN: ExtractHeadNodInput,
    Gesture.BROWS_UP: ExtractBrowsInput,
    Gesture.BROWS_DOWN: ExtractBrowsInput,
    Gesture.BLINK_LEFT: ExtractBlinkInput,
    Gesture.BLINK_RIGHT: ExtractBlinkInput,
    Gesture.BLINK_BOTH: ExtractBlinkInput,
    Gesture.PUCKER: ExtractPuckerInput,
    Gesture.SMILE: ExtractSmileInput,
    Gesture.SMIRK_LEFT: ExtractSmileInput,
    Gesture.SMIRK_RIGHT: ExtractSmileInput,
    }

assert set(EXTRACTOR_CLASSES) == set(RECORDABLE_GESTURES)

# Each group's model inputs: its parts' channels, concatenated in order.
# Changing these changes the model's inputs (bump FORMAT_VERSION in model.py).
GROUP_EXTRACTOR_PARTS = {
    "eyes_brows": (ExtractBlinkInput, ExtractBrowsInput),
    "mouth": (ExtractPuckerInput, ExtractSmirkInput),
    "head": (ExtractHeadTiltInput, ExtractHeadTurnInput, ExtractHeadNodInput),
    "shoulders": (ExtractShoulderInput,),
    }

assert set(GROUP_EXTRACTOR_PARTS) == {g.name for g in GESTURE_GROUPS}


class GroupExtractInput(BaseExtractInput):
    """A gesture group's input channels (see GROUP_EXTRACTOR_PARTS)."""

    def __init__(self, group, cam_uid=None):
        super().__init__(cam_uid=cam_uid)
        self.group = get_gesture_group(group)
        self.parts = [
            cls(cam_uid=cam_uid)
            for cls in GROUP_EXTRACTOR_PARTS[self.group.name]]

    @property
    def source(self):
        return self.group.source

    def extract_from_cam_data(self, cam_data):
        if self.source == "face":
            ts_arr = cam_data["face_ts"]
            kwargs = dict(
                face_blendshapes=cam_data["face_blendshapes"],
                face_transforms=cam_data["face_transforms"],
                )
        else:
            ts_arr = cam_data["pose_ts"]
            kwargs = dict(pose_landmarks=cam_data["pose_landmarks"])
        return ts_arr, self.extract_live(timestamp=ts_arr, **kwargs)

    def extract_live(self, **kwargs):
        signals = [part.extract_live(**kwargs) for part in self.parts]
        if any(s is None for s in signals):
            return None
        signals = np.concatenate(signals, axis=1)
        return signals.astype(np.float32, copy=False)


def get_extractor(gesture, cam_uid=None):
    return EXTRACTOR_CLASSES[as_gesture(gesture)](cam_uid=cam_uid)


def get_group_extractor(group, cam_uid=None):
    return GroupExtractInput(group, cam_uid=cam_uid)


@dataclass
class GestureRecording:
    """A calibration recording prepared for training its gesture's group.

    Rows are the camera's samples of the group's landmark stream. ``signals``
    are the group's input channels as trained on (despiked within gesture
    windows); ``raw_signals`` are the same rows as live inference sees them.
    ``target`` is the gesture's activation in [0, 1], aligned with the
    user's movement one repetition at a time.
    """

    path: str
    gesture: Gesture
    cam_uid: str
    ts: np.ndarray
    signals: np.ndarray
    raw_signals: np.ndarray
    target: np.ndarray
    cam_data: dict = field(repr=False)

    @property
    def group(self):
        return get_gesture_group(self.gesture)

    @property
    def name(self):
        return os.path.basename(os.path.normpath(self.path))

    def __len__(self):
        return len(self.ts)

    def reps(self):
        """(start, stop) row index pairs of each repetition."""
        return find_reps(self.target)

    def take(self, index):
        """A copy restricted to the given rows (a slice or index array)."""
        return replace(
            self,
            ts=self.ts[index],
            signals=self.signals[index],
            raw_signals=self.raw_signals[index],
            target=self.target[index],
            )


class RecordingSettings:
    """Alignment settings for :func:`load_gesture_recording`."""

    # Largest per-repetition shift after aligning the whole recording
    rep_shift_seconds = 0.3

    # ...and at most this fraction of the shortest pause, so that shifted
    # repetitions can't collide
    rep_shift_pause_ratio = 0.4


def load_gesture_recording(raw_data, cam_uid=None, gesture=None):
    """Prepare one calibration recording for training (GestureRecording).

    1. The group's channels and the gesture's own channels are extracted
       from the camera's stream; both are despiked.
    2. The target is aligned with the gesture's own (despiked) channels: once
       for the whole recording, then one repetition at a time.
    3. The silence before the first repetition is dropped.
    4. Training signals are despiked only within (dilated) gesture windows.
       Elsewhere they stay raw, as live inference sees them, so that short
       involuntary movements (e.g. natural blinks) remain as negatives.
    """
    raw_data = as_raw_data(raw_data)
    info = raw_data.data["meta"]
    if gesture is None:
        gesture = get_recording_gesture(info)
        if gesture is None:
            raise ValueError(f"{raw_data.path}: not a gesture recording")
    gesture = as_gesture(gesture)
    if gesture not in RECORDABLE_GESTURES:
        raise ValueError(f"{gesture.name} has no recordings of its own")
    if not raw_data.data.get("targets"):
        raise ValueError(f"{raw_data.path}: no target data")

    cam_uid, cam_data = get_camera_data(raw_data, cam_uid=cam_uid)
    group_ext = get_group_extractor(get_gesture_group(gesture), cam_uid)
    align_ext = get_extractor(gesture, cam_uid)

    # Target activation on its own clock
    _targets = raw_data.data["targets"]
    targ_ts = sync_ts(_targets["target_ts"], _targets["target_ts_recv"])
    targ = get_activation_target(raw_data)

    # Inputs: the group's channels and the gesture's own share timestamps
    input_ts, raw_sig = group_ext.extract_from_cam_data(cam_data)
    _ts, align_sig = align_ext.extract_from_cam_data(cam_data)
    assert len(input_ts) == len(raw_sig) == len(align_sig)
    assert input_ts.ndim == 1 and raw_sig.ndim == 2
    if len(input_ts) < 2:
        raise ValueError(f"{raw_data.path}: no landmark data")

    # Remove tracking glitches before they skew phase alignment
    clean_sig = group_ext.despike(input_ts, raw_sig)
    align_sig = align_ext.despike(input_ts, align_sig)

    # Find data indices that align targets with signal such
    # all data shares a common set of timestamps
    targ_idx, input_idx = align_timestamps(targ_ts, input_ts)
    targ = targ[targ_idx]
    ts = input_ts[input_idx]
    raw_sig = raw_sig[input_idx]
    clean_sig = clean_sig[input_idx]
    align_sig = normalize_L1(align_sig[input_idx])

    # Find the optimal phase offset that aligns the "energy" of the
    # targets with that of the signal. This should remove some of
    # the unwanted influence of reaction time on the recordings.
    shift = align_phase(ts, align_sig, normalize_L1(targ), info)
    targ = apply_phase_shift(targ, shift)[:, 0]

    # Then refine the alignment one repetition at a time
    fps = estimate_fps(ts)
    limit_seconds = min(
        RecordingSettings.rep_shift_seconds,
        RecordingSettings.rep_shift_pause_ratio * get_min_pause(info))
    targ = align_reps(get_energy(align_sig), targ, int(limit_seconds * fps))

    # Remove initial "silence" in target stream
    reps = find_reps(targ)
    if not reps:
        raise ValueError(f"{raw_data.path}: no gesture repetitions found")
    j = reps[0][0]
    ts, targ = ts[j:], targ[j:]
    raw_sig, clean_sig = raw_sig[j:], clean_sig[j:]

    # Despike gesture windows only
    half_window = group_ext.despike_half_window(ts)
    window = dilate(targ > REP_EPS, half_window)
    signals = np.where(window[:, None], clean_sig, raw_sig)

    return GestureRecording(
        path=raw_data.path,
        gesture=gesture,
        cam_uid=cam_uid,
        ts=ts,
        signals=signals.astype(np.float32),
        raw_signals=raw_sig.astype(np.float32),
        target=targ.astype(np.float32),
        cam_data=cam_data,
        )


def _recording_time(path, meta):
    time_ms = meta.get('time_ms')
    if time_ms is None:
        try:
            time_ms = int(os.path.basename(path).split('_')[-1])
        except ValueError:
            time_ms = 0
    return time_ms


def resolve_cam_uid(prefix, gesture_dir=None):
    """The full camera UID matching a prefix (e.g. the 6 characters in file
    names), from the gesture recordings' metadata."""
    gesture_dir = gesture_dir or get_gesture_dir()
    found = set()
    for name in os.listdir(gesture_dir):
        meta_path = os.path.join(gesture_dir, name, META_FILE_NAME)
        if not os.path.isfile(meta_path):
            continue
        with open(meta_path) as f:
            meta = json.load(f)
        for cam in meta.get('cameras') or []:
            uid = cam.get('camera_uid') or ''
            if uid.startswith(prefix):
                found.add(uid)
    if len(found) != 1:
        raise ValueError(f'Camera UID prefix {prefix!r} matches {found}')
    return found.pop()


def find_gesture_recordings(cam_uid, gesture_dir=None):
    """Newest calibration recording of each gesture for a camera.

    Returns ``{Gesture: path}`` in Gesture order. Older recordings of a
    gesture are ignored, so recalibrating a gesture replaces its data.
    """
    gesture_dir = gesture_dir or get_gesture_dir()
    newest = {}
    for name in os.listdir(gesture_dir):
        path = os.path.join(gesture_dir, name)
        meta_path = os.path.join(path, META_FILE_NAME)
        if not os.path.isfile(meta_path):
            continue
        try:
            with open(meta_path) as f:
                meta = json.load(f)
        except (OSError, ValueError) as e:
            logger.warning("Skipping unreadable recording %s: %s", path, e)
            continue

        try:
            gesture = as_gesture(get_recording_gesture(meta))
        except (KeyError, TypeError):
            continue
        if gesture not in RECORDABLE_GESTURES:
            continue

        # The recording must hold this camera's data
        cam_uids = {c.get('camera_uid') for c in meta.get('cameras') or []}
        cam_path = os.path.join(path, f'camera_{cam_uid[:6]}.npz')
        if cam_uid not in cam_uids or not os.path.isfile(cam_path):
            continue

        time_ms = _recording_time(path, meta)
        if gesture not in newest or time_ms > newest[gesture][0]:
            newest[gesture] = (time_ms, path)

    return {
        g: newest[g][1]
        for g in sorted(newest, key=lambda g: g.value)}
