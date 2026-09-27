import json
import logging
import matplotlib.pyplot as plt
import numpy as np
import os
import rich  # noqa: F401
import typing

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
        cam_data = cameras[cam_uid]
    else:
        if len(cameras) > 1:
            raise ValueError(
                'Data from more than one camera available; '
                'must provide camera UID')
        cam_uid, cam_data = next(iter(cameras.items()))
    return cam_uid, cam_data


class BaseExtractInput:

    def _validate_raw_data(self, raw_data):

        # Validate RawData object
        if isinstance(raw_data, RawData):
            pass
        elif isinstance(raw_data, str):
            raw_data = load_raw_data(raw_data)[0]
            assert isinstance(raw_data, RawData)
        else:
            raise TypeError('Invalid raw data path or object')

        return raw_data

    def __call__(
            self,
            raw_data: str | RawData,
            cam_uid: str | None = None,
            ):

        # Extract data stream from single camera
        raw_data = self._validate_raw_data(raw_data)
        info = raw_data.data['meta']
        cam_uid, cam_data = get_camera_data(raw_data, cam_uid=cam_uid)

        # Target data
        _targets = raw_data.data['targets']
        targ_ts = sync_ts(_targets['target_ts'], _targets['target_ts_recv'])
        targ_vel = _targets['target_vel']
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
        raise NotImplementedError


class ExtractShoulderInput(BaseExtractInput):

    LEFT = 'left'
    RIGHT = 'right'

    def __init__(self, side):
        assert side in (self.LEFT, self.RIGHT)
        self._side = side

    def extract_signal(self, cam_data):

        ts = cam_data['pose_ts']
        pose_landmarks = cam_data['pose_landmarks']

        # Shoulder data
        k = 11 if self._side == self.LEFT else 12
        X = pose_landmarks[:, k]

        # Anchor relative to other shoulder
        j = 12 if self._side == self.LEFT else 11
        anchor = pose_landmarks[:, j]
        X1 = X - anchor

        # Also use average nose and mouth position as an anchor
        anchor = pose_landmarks[:, [0, 9, 10]].mean(1)
        X2 = X - anchor

        X = np.stack([X1, X2], 2)

        # Drop Z axis (depth) because it's too noisy
        # X = X[:, :2]

        X = X.reshape(-1, 6)

        return ts, X


def build_dataset(
    source_paths,
    window_size=128,
    window_stride=2,
    test_ratio=0.2,
):
    # Create rolling windows from aligned data
    records = []
    aligned = []
    fps_arr = []
    X, Y = [], []
    for path in source_paths:
        rec = load_record(path)
        ts, sig, targ = load_and_align(rec)
        fps = estimate_fps(ts)
        _X, _Y = create_windows(
            sig, targ,
            window_size=window_size,
            stride=window_stride,
            )
        records.append(rec)
        aligned.append((ts, sig, targ))
        fps_arr.append(fps)
        X.append(_X)
        Y.append(_Y)
    X = np.concatenate(X, 0)
    Y = np.concatenate(Y, 0)

    # Sanity check: All inputs are expected to have similar FPS
    fps_arr = np.asarray(fps_arr)
    fps = np.median(fps_arr)
    if not np.all(np.abs(fps_arr - fps) < 5):
        raise ValueError(f'Dissimilar FPS values: {fps_arr}')

    # Create a train/test split by shuffling contiguous blocks of data
    # rather than shuffling rows. While not ideal, this should minimize
    # the effects of window leakage between train and test datasets.
    # I'm accepting this tradeoff for now because in our final automated
    # training system, all available data will be used for training.
    (X_train,
     Y_train,
     X_test,
     Y_test) = blocked_shuffle_split(X, Y, 2*window_size, test_ratio)

    return X_train, Y_train, X_test, Y_test


def _test():

    path = '/home/rtaylor/Workspace/eyetek/sandbox/notes/record_1790100287882'

    extract = ExtractShoulderInput('right')
    ts, sig, targ = extract(path)

    print('ts:', ts.shape)
    print('sig:', sig.shape)
    print('targ:', targ.shape)
    # ts: (757,)
    # sig: (757, 2)
    # targ: (757, 1)

    plt.plot(ts, sig)
    plt.plot(ts, targ)
    plt.show()


if __name__ == '__main__':
    _test()





