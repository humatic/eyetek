import numpy as np
import os
import rich
import torch

from .intrinsics import SystemIntrinsics
from .run_data import RunData, load_runs, INCH_TO_CM


def extract_blendshapes(blendshapes):
    """
    Extract blendshapes of interest (related to the eyes):

        9 eyeBlinkLeft
        10 eyeBlinkRight
        11 eyeLookDownLeft
        12 eyeLookDownRight
        13 eyeLookInLeft
        14 eyeLookInRight
        15 eyeLookOutLeft
        16 eyeLookOutRight
        17 eyeLookUpLeft
        18 eyeLookUpRight
        19 eyeSquintLeft
        20 eyeSquintRight
        21 eyeWideLeft
        22 eyeWideRight

    """
    assert blendshapes.shape[-1] == 52
    idx = slice(9, 23)
    if blendshapes.ndim == 2:
        return blendshapes[:, idx]
    return blendshapes[idx]


# TODO: remove
def validate_raw_data_paths(paths):
    if isinstance(paths, str):
        paths = [paths]
    data_paths = []
    for _path in paths:
        if not os.path.exists(_path):
            raise OSError(f'Path does not exist: {_path}')
        elif os.path.isfile(_path):
            data_paths.append(_path)
        elif os.path.isdir(_path):
            for root, dirs, files in os.walk(_path):
                for p in files:
                    if not p.endswith('.npz'):
                        continue
                    p = os.path.join(root, p)
                    data_paths.append(p)
    return data_paths


class IdxLookup:

    def __init__(self):
        self._map = dict()
        self._idx = 0

    def __len__(self):
        return len(self._map)

    def __getitem__(self, t):
        i = self._map.get(t, None)
        if i is None:
            i = self._idx
            self._map[t] = i
            self._idx += 1
        return i


def align_timestamps(targ_ts, face_ts, tol=200):
    """
    Each row of input data must be aligned with a corresponding target, but
    the timestamps for each do not correspond by default. We must find which
    target is currently active whenever a new row of input data comes in.
    """
    assert targ_ts.ndim == face_ts.ndim == 1
    assert np.all(targ_ts[:-1] <= targ_ts[1:])  # sorted
    assert np.all(face_ts[:-1] <= face_ts[1:])  # sorted

    targ_idx = np.searchsorted(targ_ts, face_ts, side='right')
    face_idx = np.arange(len(face_ts))
    assert len(face_idx) == len(targ_idx)

    # Find corresponding index pairs
    targ_idx -= 1
    mask = targ_idx >= 0
    face_idx = face_idx[mask]
    targ_idx = targ_idx[mask]
    assert np.all(targ_ts[targ_idx] <= face_ts[face_idx])

    # Exclude pairs that exceed a given tolerance in milliseconds
    mask = (face_ts[face_idx] - targ_ts[targ_idx]) <= tol
    face_idx = face_idx[mask]
    targ_idx = targ_idx[mask]

    return targ_idx, face_idx


def prep_input_data(run_arr, run_ids=None):

    if not all(isinstance(run, RunData) for run in run_arr):
        raise TypeError('List of RunData expected')
    if run_ids is None:
        # Generate dummy run_id list on the fly
        run_ids = list(range(len(run_arr)))
    if len(run_arr) != len(run_ids):
        raise ValueError('Run array and ID array not same length')

    full_data = []
    dtype = np.float32
    for run_id, data in zip(run_ids, run_arr):

        # Align targets with input data
        targ_idx, face_idx = align_timestamps(data.target_ts, data.face_ts)


        raise

        data.face_landmarks
        data.face_blendshapes
        data.face_transforms
        data.target_origin
        data.target_coord


        # Extract arrays and ensure correct dtype
        targets = torch.tensor(d['targets'].astype(dtype))
        landmarks = torch.tensor(d['landmarks'].astype(dtype))
        blendshapes = torch.tensor(d['blendshapes'].astype(dtype))
        transforms = torch.tensor(d['transforms'].astype(dtype))
        origins = torch.tensor(d['origins'].astype(dtype))
        assert len({x.shape[0] for x in (
            targets, landmarks, blendshapes, transforms, origins)}) == 1

        # Repeat run_id for all rows
        run_id_vec = torch.empty(len(targets), dtype=int)
        run_id_vec[:] = run_id

        # Convert targets and origins from pixels to centimeters
        meta = d['meta']
        screen = meta['screen']
        # rich.print(screen)
        ppcm = INCH_TO_CM * screen['physicalDotsPerInch']
        targets /= ppcm
        origins /= ppcm

        # Get physical screen size
        win_w, win_h = get_screen_dims(meta)
        screen_dims = torch.empty((len(targets), 2), dtype=torch.float32)
        screen_dims[:, 0] = win_w
        screen_dims[:, 1] = win_h

        # Sanity check. Note that depending on what information the
        # underlying system provides the value for `physicalSize` might
        # not be entirely accurate.
        assert targets.min() >= 0
        assert (targets <= screen_dims + 5).all()

        # Adjust the targets by their individual origin locations (the
        # absolute window position on the screen at the time the target
        # was recorded). Doing so puts the targets in relation to the top
        # left corner of the physical monitor(s). Note that in multi-
        # monitor setups, the origin may be virtual in that it exists
        # outside of the physical monitor in which the recording was made.
        targets += origins

        # TODO: Make the targets in relation to a common origin. In other
        # words, add the origins to their corresponding targets, but
        # subtract the common origin such that the targets stay mostly
        # close to (0, 0). For example, if all origins are greater than
        # (1920, 20), then use that as the common origin. Keeping the
        # targets as close as possible to (0, 0) may make solving for the
        # virtual cameras more consistent. Be careful though, because this
        # common origin will need to be subtracted from the absolute window
        # position during inferencing as well.

        # Compute bin IDs for the targets
        bin_id_vec = get_target_bins(targets, bin_count=target_bins)

        # Extract blendshapes of interest (related to the eyes)
        blendshapes = extract_blendshapes(blendshapes)

        # Join it all together add to full data
        data = (
            targets,
            landmarks,
            blendshapes,
            transforms,
            image_dims,
            screen_dims,
            run_id_vec,
            bin_id_vec,
            )
        assert len({x.shape[0] for x in data}) == 1
        full_data.append(data)

    # Concat tensors from different runs along batch dim
    full_data = [torch.cat(col, 0) for col in zip(*full_data)]

    return full_data


def get_screen_dims(meta):
    # Physical screen dimensions (width, height) in centimeters per run.
    # Note that depending on what information the underlying system
    # provides the value for `physicalSize` might not be entirely accurate.
    win_w, win_h = meta['screen']['physicalSize']  # millimeters
    win_w /= 10
    win_h /= 10
    return win_w, win_h


def get_target_bins(targets, bin_count=None):

    # Default bin count
    bin_count = 10 if bin_count is None else bin_count

    # Use same range for both horizontal and vertical bins
    bounds = torch.linspace(targets.min(), targets.max(), bin_count + 1)

    # Sort targets into horizontal and vertical bins
    bins = torch.bucketize(targets, bounds, right=False)
    bins[bins == 0] = 1  # move points on lower bound into first bin
    bins -= 1
    assert bins.min() == 0 and bins.max() == bin_count - 1

    # Combine x and y bin indices into single index
    bin_ids = bins[:, 1] * bin_count + bins[:, 0]

    return bin_ids


class DictDataLoader(torch.utils.data.DataLoader):

    def __init__(self, dataset, **kwargs):
        super().__init__(dataset, **kwargs)
        _dataset = self.dataset
        if isinstance(_dataset, torch.utils.data.dataset.Subset):
            _dataset = _dataset.dataset
        assert hasattr(_dataset, 'KEYS')
        self._keys = _dataset.KEYS

    def __iter__(self):
        for tup in super().__iter__():
            yield dict(zip(self._keys, tup))


class DataSplitter:

    def __init__(self, split_ratio=0.75, random_split=True):
        self.split_ratio = split_ratio
        self.random_split = random_split

    def __call__(self, size):
        indices = np.arange(size)
        ratio = self.split_ratio
        train_size = int(ratio * size)
        train_mask = np.zeros(size, dtype=bool)
        if self.random_split:
            idx = np.random.choice(indices, size=train_size, replace=False)
            train_mask[idx] = True
        else:
            train_mask[:train_size] = True

        assert train_mask.sum() == train_size

        return train_mask


class ModelDataset(torch.utils.data.TensorDataset):

    KEYS = (
        'targets',
        'landmarks',
        'blendshapes',
        'transforms',
        'image_dims',
        'screen_dims',
        'run_ids',
        'bin_ids',
        )

    def __init__(self, tensors):
        super().__init__(*tensors)

        # Map to quickly retrieve column index for key
        self._key_to_col = {k: i for i, k in enumerate(self.KEYS)}

    def get_column(self, key):
        i = self._key_to_col[key]
        return self.tensors[i]

    def get_column_index(self, key):
        return self._key_to_col[key]


class BaseDataManager:

    def __init__(self, model):

        # Parent model
        self._model = model

    def get_data_splitter(self, **kwargs):
        return DataSplitter(**kwargs)

    def get_train_mask(self, size, **kwargs):
        split = self.get_data_splitter(**kwargs)
        train_mask = split(size)
        return train_mask

    def init_data_loader(self, *args, **kwargs):
        return DictDataLoader(*args, **kwargs)

    def get_data_loaders(self, **kwargs):
        raise NotImplementedError

    def get_full_data_loader(self, **kwargs):
        raise NotImplementedError


class ModelDataManager(BaseDataManager):

    ModelDataset = ModelDataset

    def load_data(self, data_paths=None, data_filter=None):

        if not data_paths:
            raise ValueError('Data paths required')

        rich.print('Data paths:', data_paths)
        rich.print('Data filter:', bool(data_filter))

        # Load data
        run_arr = load_runs(data_paths, data_filter=data_filter)

        # Register runs and cameras with intrinsics module
        system = self._model.system
        assert isinstance(system, SystemIntrinsics)
        id_arr = system.configure(run_arr)
        run_ids, cam_ids = zip(*id_arr)
        assert len(run_ids) == len(run_arr)

        # Optionally update the default run ID to one found in the new data
        # if update_default_run_id:
        #     rich.print('Setting default run ID:', run_ids[0])
        #     system.set_default_run_id(run_ids[0])

        # Prepare model input tensors
        full_data = prep_input_data(run_arr, run_ids=run_ids)

        return full_data

    def get_data_loaders(
            self,
            batch_size=5000,
            split_ratio=0.75,
            **kwargs
            ):

        # Load data
        data = self.load_data(**kwargs)
        dataset = self.ModelDataset(data)
        nrows = len(dataset)
        rich.print(f'Loaded {nrows} rows of data')

        # Determine training-validation split
        train_mask = self.get_train_mask(nrows, split_ratio=split_ratio)

        # Prepare training and testing datasets
        indices = np.arange(len(dataset))
        train_ds = torch.utils.data.Subset(dataset, indices[train_mask])
        test_ds = torch.utils.data.Subset(dataset, indices[~train_mask])
        assert len(train_ds) == train_mask.sum()
        assert len(test_ds) == (~train_mask).sum()
        rich.print('Train size: %i' % len(train_ds))
        rich.print('Test size: %i' % len(test_ds))

        # Instantiate data loaders
        train_loader = test_loader = None
        if len(train_ds) > 0:
            train_loader = self.init_data_loader(
                train_ds, batch_size=batch_size, shuffle=True)
        if len(test_ds) > 0:
            test_loader = self.init_data_loader(
                test_ds, batch_size=batch_size, shuffle=True)

        return train_loader, test_loader
