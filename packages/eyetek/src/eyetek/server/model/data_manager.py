import numpy as np
import os
import rich
import torch
import typing

from ..camera import create_camera_uid
from ..data_loader import load_raw_data, RawData
from .intrinsics import SystemIntrinsics


INCH_TO_CM = 1 / 2.54


class RunData(typing.NamedTuple):
    run_uid: str
    camera_uid: str
    record_uid: str
    created: int
    ppcm: float  # pixels per centimeter
    face_ts: np.ndarray | None
    face_landmarks: np.ndarray | None
    face_blendshapes: np.ndarray | None
    face_transforms: np.ndarray | None
    target_ts: np.ndarray | None
    target_origin: np.ndarray | None
    target_coord: np.ndarray | None
    target_vel: np.ndarray | None
    target_moving: np.ndarray | None  # to support V2


def _normalize_runs_v1(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 1

    # Create run UID from creation time
    data = raw_data.data
    created = data['time'] * 1000
    record_uid = str(created).zfill(32)  # pad time with zeros
    run_uid = record_uid
    assert len(run_uid) == 32

    # Convert simple label into UID of proper length
    cam_uid = create_camera_uid(id=data['camera_id'])

    # Pixels per centimeter
    ppcm = INCH_TO_CM * data['win_ppi']
    win_w = data['win_w']
    win_h = data['win_h']

    targets, landmarks, blendshapes, transforms = zip(*data['data'])
    landmarks = np.stack(landmarks, 0).astype(np.float32)
    blendshapes = np.stack(blendshapes, 0).astype(np.float32)
    transforms = np.stack(transforms, 0).astype(np.float32)
    targets = np.asarray(targets, dtype=np.float32)
    targets *= np.array([[win_w, win_h]])  # from [0, 1] range to pixels

    return [RunData(
        run_uid=run_uid,
        camera_uid=cam_uid,
        record_uid=record_uid,
        created=created,
        ppcm=ppcm,
        face_ts=None,
        face_landmarks=landmarks,
        face_blendshapes=blendshapes,
        face_transforms=transforms,
        target_ts=None,
        target_origin=None,
        target_coord=targets,
        target_vel=None,
        target_moving=None,
        )]


def _normalize_runs_v2(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 2

    data = raw_data.data

    # Run UID should be a 32 character hex string (uuid4)
    record_uid = data['uid']
    run_uid = record_uid
    assert len(run_uid) == 32

    # The platform ID produced by the camera thread is the closest
    # thing we currently have for uniquely identifying the camera
    cam_uid = create_camera_uid(id=data['meta']['platform']['id'])

    # Pixels per centimeter
    ppi = data['meta']['screen']['physicalDotsPerInch']
    ppcm = INCH_TO_CM * ppi

    return [RunData(
        run_uid=run_uid,
        camera_uid=cam_uid,
        record_uid=record_uid,
        created=data['created'],
        ppcm=ppcm,
        face_ts=data['timestamps'],
        face_landmarks=data['landmarks'],
        face_blendshapes=data['blendshapes'],
        face_transforms=data['transforms'],
        target_ts=data['timestamps'],
        target_origin=data['origins'],
        target_coord=data['targets'],
        target_vel=None,
        target_moving=data['moving'],
        )]


def _normalize_runs_v3(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 3

    cameras = raw_data.data['cameras']
    targets = raw_data.data['targets']
    meta = raw_data.data['meta']
    created = meta['time_ms']
    record_uid = meta['uid']
    assert len(record_uid) == 32

    # Pixels per centimeter
    ppi = meta['extra']['screen']['physicalDotsPerInch']
    ppcm = INCH_TO_CM * ppi

    runs = []
    for cam_uid, cam_data in cameras.items():

        # Create run_id by joining camera UID and record UID up to 32 chars
        run_uid = cam_uid[:16]
        run_uid += record_uid[:32-len(run_uid)]
        assert len(run_uid) == 32

        # Convert velocity to moving boolean arr
        moving = None
        if targets.get('target_vel') is not None:
            vel = targets['target_vel']
            moving = np.all(vel > 1e-12, axis=1)

        runs.append(RunData(
            run_uid=run_uid,
            camera_uid=cam_uid,
            record_uid=record_uid,
            created=created,
            ppcm=ppcm,
            face_ts=cam_data.get('face_ts'),
            face_landmarks=cam_data.get('face_landmarks'),
            face_blendshapes=cam_data.get('face_blendshapes'),
            face_transforms=cam_data.get('face_transforms'),
            target_ts=targets.get('target_ts'),
            target_origin=targets.get('target_origin'),
            target_coord=targets.get('target_coord'),
            target_vel=targets.get('target_vel'),
            target_moving=moving,
            ))

    return runs


def normalize_runs(raw_data_arr):
    """
    Convert list of RawData objects to list of normalized RunData objects.
    """
    if not all(isinstance(raw, RawData) for raw in raw_data_arr):
        raise TypeError('List of RawData expected')

    methods = {
        1: _normalize_runs_v1,
        2: _normalize_runs_v2,
        3: _normalize_runs_v3,
        }
    runs = []
    for raw in raw_data_arr:
        normalize = methods[raw.ver]
        runs += normalize(raw)

    return runs


def load_runs(*paths):
    """
    Scan one or more system paths for recordings, load and normalize the
    raw data, and return a list of unique RunData objects.
    """
    arr = load_raw_data(*paths)
    return normalize_runs(arr)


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


def prep_input_data(
        raw_data,
        run_ids=None,
        inc_transit=False,
        target_bins=None,
        ):

    if run_ids is None:
        # Generate dummy run_id list on the fly
        lookup = IdxLookup()  # throw-away lookup
        run_ids = [lookup[d['uid']] for d in raw_data]

    full_data = []
    dtype = np.float32
    for run_id, d in zip(run_ids, raw_data):

        # Extract arrays and ensure correct dtype
        targets = torch.tensor(d['targets'].astype(dtype))
        landmarks = torch.tensor(d['landmarks'].astype(dtype))
        blendshapes = torch.tensor(d['blendshapes'].astype(dtype))
        transforms = torch.tensor(d['transforms'].astype(dtype))
        origins = torch.tensor(d['origins'].astype(dtype))
        image_dims = torch.tensor(d['image_dims'].astype(dtype))
        moving = torch.tensor(d['moving'])
        assert len({x.shape[0] for x in (
            targets, landmarks, blendshapes, transforms, origins,
            image_dims, moving)}) == 1

        # Use the `moving` booleans to optionally mask out moving targets
        if not inc_transit:
            targets = targets[~moving]
            landmarks = landmarks[~moving]
            blendshapes = blendshapes[~moving]
            transforms = transforms[~moving]
            origins = origins[~moving]
            image_dims = image_dims[~moving]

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

    def load_data(
            self,
            data_paths=None,
            data_filter=None,
            include_transit=False,
            target_bins=None,
            update_default_run_id=True,
            ):

        if not data_paths:
            raise ValueError('Data paths required')

        rich.print('Data paths:', data_paths)
        rich.print('Data filter:', bool(data_filter))
        rich.print('Include transit:', bool(include_transit))

        # Load data
        # TODO: utilize load_runs
        data_paths = validate_raw_data_paths(data_paths)
        raw_data = load_raw_data(data_paths, data_filter=data_filter)

        # Register runs and cameras with intrinsics module
        system = self._model.system
        assert isinstance(system, SystemIntrinsics)
        id_arr = system.configure(raw_data)
        run_ids, cam_ids = zip(*id_arr)
        assert len(run_ids) == len(raw_data)

        # Optionally update the default run ID to one found in the new data
        if update_default_run_id:
            rich.print('Setting default run ID:', run_ids[0])
            system.set_default_run_id(run_ids[0])

        # Prepare model input tensors
        full_data = prep_input_data(
            raw_data,
            run_ids=run_ids,
            inc_transit=include_transit,
            target_bins=target_bins,
            )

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
