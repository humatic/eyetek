import json
import numpy as np
import os
import rich
import time
import torch
import uuid

from operator import itemgetter
from torch.utils.data import DataLoader as TorchDataLoader

from ..utils import INCH_TO_CM, get_camera_specs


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


def unpack_camera_result(result):

    landmarks = result.face_landmarks[0]
    landmarks = np.array([[p.x, p.y, p.z] for p in landmarks])

    blendshapes = result.face_blendshapes[0]
    blendshapes = np.array([x.score for x in blendshapes])

    transforms = result.facial_transformation_matrixes[0]

    return landmarks, blendshapes, transforms


def save_recording(file_path, results, meta):

    # Sort results
    results = sorted(results.items(), key=itemgetter(0))

    data = []
    blendshape_names = None
    for t, d in results:
        if ('face_result' not in d) or ('target' not in d):
            continue

        result = d['face_result']
        try:
            landmarks, blendshapes, transforms = unpack_camera_result(result)
        except IndexError:
            continue

        if blendshape_names is None:
            blendshape_names = tuple(
                x.category_name for x in result.face_blendshapes[0])

        image_dims = d['face_image_shape'][-2::-1]  # (width, height) pair

        data.append((
            t,
            d['target'],
            d['origin'],
            d['moving'],
            landmarks,
            blendshapes,
            transforms,
            image_dims,
            ))

    # Stack into numpy arrays
    data = [np.stack(arr) for arr in zip(*data)]

    # Convert meta info to JSON to avoid using pickle
    rich.print(meta)
    meta['blendshapes'] = blendshape_names
    meta = json.dumps(meta)

    # Save to a compressed numpy file
    kwargs = {
        'timestamps':  data[0],
        'targets':     data[1],
        'origins':     data[2],
        'moving':      data[3],
        'landmarks':   data[4],
        'blendshapes': data[5],
        'transforms':  data[6],
        'image_dims':  data[7],
        'meta':        meta,
        'uid':         uuid.uuid4().hex,
        'created':     int(time.time() * 1000),
        }
    np.savez_compressed(file_path, **kwargs)
    print(f'Saved results to: {file_path}')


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


class RunInfo:

    """
    Basically a lookup table that can be used to retrieve arbitrary data
    related to specific runs.
    """

    def __init__(self):
        self._meta = {}
        self._run_lookup = IdxLookup()  # run (uuid) -> run (int)
        self._run_to_cam = {}  # run (int) -> camera (str)
        self._screen_dims = {}  # run (int) -> screen dims (float, float)
        self._compiled = False

    def get_run_id(self, data):
        self.assert_compiled()
        uid = data['uid']
        run_id = self._run_lookup[uid]
        return run_id

    def register(self, data):

        if self._compiled:
            raise RuntimeError('Already compiled')

        # Save meta info
        uid = data['uid']
        meta = data['meta']
        self._meta[uid] = meta

        # Get a unique integer ID for the run
        run_id = self._run_lookup[uid]

        # The platform ID produced by the camera thread is the closest
        # thing we currently have for uniquely identifying the camera
        cam_uid = meta['platform']['id']
        self._run_to_cam[run_id] = cam_uid

        # Physical screen dimensions (width, height) in centimeters per run.
        # Note that depending on what information the underlying system
        # provides the value for `physicalSize` might not be entirely accurate.
        self._screen_dims[run_id] = get_screen_dims(meta)

        return run_id

    def compile(self):
        self._compiled = True

        # Turn run-to-screen-dim map into a tensor
        x = torch.empty((len(self._run_lookup), 2), dtype=torch.float32)
        x[:] = -1
        for run_id, (win_w, win_h) in self._screen_dims.items():
            x[run_id, 0] = win_w
            x[run_id, 1] = win_h
        self._screen_dims = x

    def assert_compiled(self):
        if not self._compiled:
            raise RuntimeError('RunInfo not compiled')

    def get_cameras(self):
        self.assert_compiled()

        # Cameras is a dict mapping all run_ids (int) to cam_ids (str)
        cameras = dict(self._run_to_cam)

        # Read known camera specs from built-in JSON file
        camera_specs = get_camera_specs()

        return cameras, camera_specs

    def get_screen_dims(self, run_ids):
        self.assert_compiled()
        return self._screen_dims[run_ids]


class DataLoader(TorchDataLoader):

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

    def __iter__(self):
        for tup in super().__iter__():
            yield dict(zip(self.KEYS, tup))

    def get_full_data(self):
        data = {}
        for d in self:
            for k, v in d.items():
                data.setdefault(k, []).append(v)
        for k in data.keys():
            data[k] = torch.concat(data[k], 0)
        return data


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


def load_raw_data(data_paths, data_filter=None):

    data = []
    for p in data_paths:
        d = dict(np.load(p, allow_pickle=False))
        d.update({
            'uid': str(d['uid']),
            'created': int(d['created']),
            'meta': json.loads(str(d['meta'])),
            'file': p,
            })
        data.append(d)

    if data_filter:
        data = filter(data_filter, data)

    data = sorted(data, key=lambda d: d['created'])

    return data


def prep_input_data(
        raw_data,
        run_ids=None,
        inc_transit=False,
        target_bins=None,
        ):

    if run_ids is None:
        # Generate run_id list on the fly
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


class Database:

    def __init__(
            self,
            *paths,
            data_filter=None,
            target_bin_count=10,
            include_transit=False,
            ):
        self._data_paths = validate_raw_data_paths(paths)
        self._data_filter = data_filter
        self._target_bin_count = target_bin_count
        self._include_transit = include_transit
        self.run_info = RunInfo()
        self._raw_data = None

    def _load_raw_data(self):

        # Load and register data only once
        if self._raw_data is not None:
            return self._raw_data

        # Load data from file
        self._raw_data = load_raw_data(
            self._data_paths, data_filter=self._data_filter)

        return self._raw_data

    def _prep_data(self, raw_data):

        # Register runs and compile info
        run_ids = [self.run_info.register(d) for d in raw_data]
        self.run_info.compile()

        # Prepare model input tensors
        full_data = prep_input_data(
            raw_data,
            run_ids=run_ids,
            inc_transit=self._include_transit,
            target_bins=self._target_bin_count,
            )

        # Index by rows
        full_data = list(zip(*full_data))

        return full_data

    def _load_and_prep(self):
        raw_data = self._load_raw_data()
        data = self._prep_data(raw_data)
        return data

    def load_by_run(
            self,
            batch_size,
            shuffle=True,
            ):
        data = self._load_and_prep()
        unique_run_ids = sorted({row[4] for row in data})
        data_by_run = {}
        for id_ in unique_run_ids:
            data_by_run[id_] = DataLoader(
                [row for row in data if row[4] == id_],
                batch_size=batch_size,
                shuffle=shuffle,
                )

        return data_by_run

    def load(
            self,
            batch_size,
            split=0.8,
            seed=None,
            shuffle=True,
            ):
        data = self._load_and_prep()
        loader_kwargs = dict(batch_size=batch_size, shuffle=shuffle)
        if split:
            gen = (
                torch.Generator().manual_seed(seed)
                if seed is not None else None)
            train_data, test_data = torch.utils.data.random_split(
                data, [split, 1-split], generator=gen)
            train_loader = DataLoader(train_data, **loader_kwargs)
            test_loader = DataLoader(test_data, **loader_kwargs)
            return train_loader, test_loader
        else:
            loader = DataLoader(data, **loader_kwargs)
            return loader

    def get_cameras(self):
        return self.run_info.get_cameras()
