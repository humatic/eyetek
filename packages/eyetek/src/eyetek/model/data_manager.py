import logging
import numpy as np
import torch

from .intrinsics import SystemIntrinsics
from .run_data import RunData, load_runs


logger = logging.getLogger(__name__)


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


def prep_input_data(run_arr, run_ids=None, target_bins=None):

    if isinstance(run_arr, RunData):
        run_arr = [run_arr]
    if not all(isinstance(run, RunData) for run in run_arr):
        raise TypeError("List of RunData objects expected")
    if run_ids is None:
        # Generate dummy run_id list on the fly
        run_ids = list(range(len(run_arr)))
    elif isinstance(run_ids, int):
        run_ids = [run_ids]
    if len(run_arr) != len(run_ids):
        raise ValueError("Run array and ID array not same length")

    full_data = []
    dtype = np.float32
    for run_id, data in zip(run_ids, run_arr):
        # Extract arrays and ensure correct dtype
        targets = torch.tensor(data.target_coord.astype(dtype))
        landmarks = torch.tensor(data.face_landmarks.astype(dtype))
        blendshapes = torch.tensor(data.face_blendshapes.astype(dtype))
        transforms = torch.tensor(data.face_transforms.astype(dtype))
        origins = torch.tensor(data.target_origin.astype(dtype))
        assert (
            len(
                {
                    x.shape[0]
                    for x in (
                        targets,
                        landmarks,
                        blendshapes,
                        transforms,
                        origins,
                    )
                }
            )
            == 1
        )
        assert targets.min() >= 0

        # Repeat run_id for all rows
        run_id_vec = torch.empty(len(targets), dtype=int)
        run_id_vec[:] = run_id

        # Convert targets and origins from pixels to centimeters
        targets /= data.ppcm
        origins /= data.ppcm

        # Adjust the targets by their individual origin locations (the
        # absolute window position on the screen at the time the target
        # was recorded). Doing so puts the targets in relation to the top
        # left corner of the physical monitor(s). Note that in multi-
        # monitor setups, the origin may be virtual in that it exists
        # outside of the physical monitor in which the recording was made.
        targets += origins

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
            run_id_vec,
            bin_id_vec,
        )
        assert len({x.shape[0] for x in data}) == 1
        full_data.append(data)

    # Concat tensors from different runs along batch dim
    full_data = [torch.cat(col, 0) for col in zip(*full_data)]

    return full_data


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


def exclude_moving_targets(data: RunData):
    """
    Filter for removing rows from RunData object that contain moving targets.
    """

    # Use the `moving` booleans to mask out moving targets
    moving = data.target_moving
    if moving is not None:
        assert len(moving) == len(data.timestamps)
        kwargs = data._asdict()
        kwargs.update(
            timestamps=data.timestamps[~moving],
            target_origin=data.target_origin[~moving],
            target_coord=data.target_coord[~moving],
            target_vel=data.target_vel[~moving],
        )
        if data.face_landmarks is not None:
            kwargs.update(
                face_landmarks=data.face_landmarks[~moving],
                face_blendshapes=data.face_blendshapes[~moving],
                face_transforms=data.face_transforms[~moving],
            )
        data = RunData(**kwargs)

    return data


class DictDataLoader(torch.utils.data.DataLoader):
    def __init__(self, dataset, **kwargs):
        super().__init__(dataset, **kwargs)
        _dataset = self.dataset
        if isinstance(_dataset, torch.utils.data.dataset.Subset):
            _dataset = _dataset.dataset
        assert hasattr(_dataset, "KEYS")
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
    # Column names, which are the model's keyword arguments (run_ids being
    # how each row's frames are routed to their camera's run)
    KEYS = (
        "targets",
        "landmarks",
        "blendshapes",
        "transforms",
        "run_ids",
        "bin_ids",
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

    def __init__(self, model):
        super().__init__(model)
        # What load_data last loaded: the runs, and their IDs in the model
        self.run_arr = []
        self.run_ids = []

    def load_data(
        self,
        data_paths=None,
        data_filter=None,
        camera_uids=None,
        runs=None,
        camera_specs=None,
    ):
        """
        Load the recordings at `data_paths` (or the given RunData `runs`),
        register their runs and cameras with the model (see
        SystemIntrinsics.configure for `camera_specs`), and return the
        model's input tensors.
        """

        if runs is None:
            if not data_paths:
                raise ValueError("Data paths required")

            logger.debug("Data paths: %s", data_paths)
            logger.debug("Data filter: %s", bool(data_filter))

            # Load data
            runs = load_runs(
                data_paths,
                data_filter=data_filter,
                require_landmarks=True,
                exclude_moving=True,
                camera_uids=camera_uids,
            )
        run_arr = list(runs)
        if not run_arr:
            raise ValueError("No usable runs in the data")

        # Register runs and cameras with intrinsics module
        system = self._model.system
        assert isinstance(system, SystemIntrinsics)
        id_arr = system.configure(run_arr, camera_specs=camera_specs)
        run_ids, cam_ids = zip(*id_arr)
        assert len(run_ids) == len(run_arr)
        self.run_arr = run_arr
        self.run_ids = list(run_ids)

        # Prepare model input tensors
        full_data = prep_input_data(run_arr, run_ids=run_ids)

        return full_data

    def get_data_loaders(self, batch_size=5000, split_ratio=0.75, **kwargs):

        # Load data
        data = self.load_data(**kwargs)
        dataset = self.ModelDataset(data)
        nrows = len(dataset)
        logger.info("Loaded %i rows of data", nrows)

        # Determine training-validation split
        train_mask = self.get_train_mask(nrows, split_ratio=split_ratio)

        # Prepare training and testing datasets
        indices = np.arange(len(dataset))
        train_ds = torch.utils.data.Subset(dataset, indices[train_mask])
        test_ds = torch.utils.data.Subset(dataset, indices[~train_mask])
        assert len(train_ds) == train_mask.sum()
        assert len(test_ds) == (~train_mask).sum()
        logger.info("Train size: %i", len(train_ds))
        logger.info("Test size: %i", len(test_ds))

        # Instantiate data loaders
        train_loader = test_loader = None
        if len(train_ds) > 0:
            train_loader = self.init_data_loader(
                train_ds, batch_size=batch_size, shuffle=True
            )
        if len(test_ds) > 0:
            test_loader = self.init_data_loader(
                test_ds, batch_size=batch_size, shuffle=True
            )

        return train_loader, test_loader
