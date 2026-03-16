import hashlib
import numpy as np
import rich
import torch
import torch.nn as nn
import torch.nn.functional as F
import uuid

from copy import deepcopy

from ..assets import get_asset_path

from .camera import (
    # Camera,
    DEFAULT_FOV,
    fov_to_embed,
    embed_to_fov,
    adjust_transform_mat,
    fix_orientation,
    )
from .torch import SaveMixin, TensorMap

from eyetek.sandbox.utils import get_camera_specs
from eyetek.sandbox.model.data import (
    validate_raw_data_paths,
    load_raw_data,
    prep_input_data,
    )


# The two eye centers of the canonical face.
LEFT_IRIS_CENTER = [3.181751, 2.635786, 3.826339]  # landmark 473
RIGHT_IRIS_CENTER = [-3.18175, 2.635786, 3.826339]  # landmark 468


DEFAULT_RUN_UID_BYTES = bytes([255]*16)  # all bits up
DEFAULT_CAM_UID_BYTES = bytes([255]*32)  # all bits up


def get_cam_uid_hash(cam_uid):
    assert isinstance(cam_uid, str)
    return hashlib.sha256(cam_uid.encode()).digest()


EYE_LANDMARKS_LEFT = [
    473,  # iris center
    474,  # iris out
    475,  # iris top
    476,  # iris in
    477,  # iris bot
    362,  # inner 1
    382,  # inner 2
    398,  # inner 3
    463,  # inner 4
    249,  # outer 1
    263,  # outer 2
    359,  # outer 3
    466,  # outer 4
]

EYE_LANDMARKS_RIGHT = [
    468,  # iris center
    471,  # iris out
    470,  # iris top
    469,  # iris in
    472,  # iris bot
    133,  # inner 1
    155,  # inner 2
    173,  # inner 3
    243,  # inner 4
    7,    # outer 1
    33,   # outer 2
    130,  # outer 3
    246,  # outer 4
]


def load_model(
        path=None,
        model_cls=None,
        device=None,
        model_args=None,
        model_kwargs=None,
        return_data=False,
        ):
    """
    Convenience method to load a model from file in a variety of contexts.
    """

    # Use base model if none provided
    path = path if path else get_asset_path('base.pt')

    # Use default model class if none provided
    model_cls = model_cls or Model

    # Validate device (use GPU if available)
    if not device:
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
    if isinstance(device, str):
        assert device in ('cpu', 'cuda')
        device = torch.device(device)

    # Load model from file
    args = model_args or []
    kwargs = model_kwargs or {}
    model, data = model_cls.from_file(path, *args, device=device, **kwargs)
    model.eval()

    # Optionally include extra data
    if return_data:
        return model, data

    return model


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
        data_paths = validate_raw_data_paths(data_paths)
        raw_data = load_raw_data(data_paths, data_filter=data_filter)

        # Register runs and cameras with intrinsics module
        id_arr = self._model.system.configure(raw_data)
        run_ids, cam_ids = zip(*id_arr)
        assert len(run_ids) == len(raw_data)

        # Optionally update the default run ID to one found in the new data
        if update_default_run_id:
            rich.print('Setting default run ID:', run_ids[0])
            self._model.system.set_default_run_id(run_ids[0])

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


class BetterSoftPlus(nn.Softplus):

    def __init__(self, yint=0.5, beta=1.0, threshold=20.0):
        super().__init__(beta=beta, threshold=threshold)
        self.scale = float(np.log(2) / beta / yint)

    def forward(self, x):
        return super().forward(x * self.scale) / self.scale


# TODO: remove this
class _OldBetterSoftPlus(nn.Softplus):

    def __init__(self, yint=0.5, beta=1.0, threshold=20.0):
        super().__init__(beta=beta, threshold=threshold)
        scale = torch.log(torch.tensor(2.)) / beta / yint
        self.register_buffer('scale', scale)

    def forward(self, x):
        return super().forward(x * self.scale) / self.scale


class ScreenProjector:

    def __init__(self):

        # Custom softplus for avoiding division-by-zero during ray tracing
        self.denom_softplus = BetterSoftPlus(yint=1e-8)

    def __call__(self, screen_origin, screen_normal, point_pos, point_ori):
        # https://samsymons.com/blog/math-notes-ray-plane-intersection/

        assert screen_origin.ndim == screen_normal.ndim == 2
        assert screen_origin.shape[-1] == screen_normal.shape[-1] == 3
        assert point_pos.ndim == point_ori.ndim == 3
        assert point_pos.shape[-1] == point_ori.shape[-1] == 3

        # Add singleton dim for broadcasting
        normal = screen_normal.unsqueeze(1)
        origin = screen_origin.unsqueeze(1)

        # Dot product of plane normal and ray orientation
        denom = (normal * point_ori).sum(-1)

        # Safeguard against orthogonality, but in practice this should be rare.
        # Note that the denominator is expected to negative 99.9% of the time
        # since the plane normal and gaze orientation should point in opposite
        # directions. That said, there may be freak edge cases which we need
        # to protect against. The following operation ensures that the denom
        # is strictly less than a small negative value.
        denom = -(self.denom_softplus(-denom) + 1e-8)

        # Compute t where ray intersects with the plane. Similar to before,
        # we'd expect the position coords to exist much deeper in negative
        # z-space than the plane's origin, thereby forcing the second dot
        # product to be strictly negative. Thus, t should almost always be
        # positive. Even if it's occasionally negative due to some freak
        # event, I'm choosing to let those slide in favor of less complexity.
        diff = origin - point_pos
        t = (diff * normal).sum(-1) / denom
        t = t.unsqueeze(-1)
        assert t.ndim == 3 and t.shape[:2] == point_pos.shape[:2]

        # Get screen intersection and drop the z column
        screen = point_pos + point_ori * t
        screen = screen[:, :, :2]

        return screen


class SystemIntrinsics(nn.Module):

    """
    Module for managing all fixed and learnable intrinsic properties for the
    entire physical system, such as camera FOV and screen plane equation w.r.t.
    the camera.
    """

    def __init__(
            self,
            max_runs=100,
            max_cams=100,
            clamp_temp=100,
            ):
        super().__init__()

        # Init all parameters and other buffers
        self.init_parameters(max_runs=max_runs, max_cams=max_cams)

        # To further constrain the screen plane, we can try clamping the
        # parameters to reasonable ranges. Let's require the following:
        # - The screen plane normal is no greater than 30 degrees off from
        #   the camera normal in either x or y directions.
        # - The screen coord along the camera's z-axis is no greater than a
        #   few units away from the origin (i.e. the plane passes very close,
        #   if not thru the camera origin).
        self.screen_normal_range = SoftClamp(
            torch.tan(torch.deg2rad(torch.tensor(-30))),
            torch.tan(torch.deg2rad(torch.tensor(30))),
            temp=torch.tensor(clamp_temp),
            )
        self.screen_origin_range = SoftClamp(
            torch.tensor(-5),
            torch.tensor(5),
            temp=torch.tensor(clamp_temp),
            )

        # Helper for projecting pos/ori vectors onto a screen
        self.screen_projector = ScreenProjector()

        # TODO: remove this
        self.denom_softplus = _OldBetterSoftPlus(yint=1e-8)

    def init_parameters(self, max_runs=None, max_cams=None):
        """
        Init or reset all module parameters and related buffers.
        """

        # Infer buffer sizes during a reset if they aren't provided
        if max_runs is None and hasattr(self, '_run_registry'):
            max_runs = len(self._run_registry)
        if max_cams is None and hasattr(self, '_cam_registry'):
            max_cams = len(self._cam_registry)
        if not (max_runs and max_cams):
            raise ValueError('Valid max_runs and max_cams values required')

        # Byte buffer for storing how unique run identifiers (strings) map
        # to integer IDs (run_id). This is populated during data loading
        # prior to training.
        _run_registry = torch.zeros((max_runs, 16), dtype=torch.uint8)
        self.register_buffer('_run_registry', _run_registry)
        self.register_buffer('_run_registry', _run_registry)
        self.register_buffer('_run_registry', _run_registry)

        # Byte buffer for storing how unique camera identifiers (strings)
        # map to integer IDs (cam_id). This is populated during data loading
        # prior to training by taking the sha256 hash of the camera's ID.
        _cam_registry = torch.zeros((max_cams, 32), dtype=torch.uint8)
        self.register_buffer('_cam_registry', _cam_registry)

        # The default run_id to use when no run_ids are provided. This is
        # useful during inferencing on a calibrated model for which the system
        # is expected to always be the same and we don't care about runs.
        # In such a case, just set the default to a representative run from
        # the cumulative training.
        default_run_id = torch.zeros(1, dtype=torch.int32)
        self.register_buffer('default_run_id', default_run_id)

        # Mapping from each run to its camera (as a unique index)
        run_to_cam = torch.empty(max_runs, dtype=torch.int32)
        run_to_cam[:] = torch.iinfo(run_to_cam.dtype).max
        self.register_buffer('run_to_cam', run_to_cam)

        # We should be able to safely assume that a camera's field of view
        # (FOV) will always be the same, regardless of with which run the
        # camera is associated. Thus the FOV can be made dependent on the
        # camera ID.
        cam_fov = torch.zeros((max_cams, 1), dtype=torch.float32)
        cam_fov[:] = fov_to_embed(DEFAULT_FOV)

        # Boolean masks indicate which entries are known a priori and should
        # remain fixed (True) and which entries must be learned (False)
        cam_fov_fixed = torch.zeros_like(cam_fov, dtype=bool)
        self.register_buffer('cam_fov_fixed', cam_fov_fixed)

        # Register masked embeddings
        self.cam_fov = self._init_embedding(cam_fov, 'cam_fov_fixed')

        # We define how the screen is positioned w.r.t. the camera with a
        # simple 3 parameter plane equation: z=ax+by+d. It is a simplification
        # of the general equation ax+by+cz+d=0, where n=(a,b,c) is the normal
        # vector of the plane, and we've set c=-1 to orient the plane in the
        # -z direction (towards the user's face).
        #
        # Once the gaze vectors have been projected onto the screen plane,
        # we'll need to apply an affine transformation to the x-y coords
        # to handle any final translations or rotations, thereby getting
        # the coords into true screen space. The affine transform requires
        # 6 additional parameters.
        #
        screen_eqn = torch.zeros((max_runs, 3+6), dtype=torch.float32)
        screen_eqn[:, [3, 6]] = 1  # set affine mat to identity
        self.screen_eqn = nn.Embedding(*screen_eqn.shape, _weight=screen_eqn)

        # Mapping from each run to an ID representing its screen. The screen
        # ID acts as proxy between the runs and the screen params, permitting
        # us to *optionally* share a single set of learnable screen equation
        # parameters across multiple runs (i.e. when the runs all use the same
        # fixed-position camera).
        run_to_screen = torch.empty(max_runs, dtype=torch.int32)
        run_to_screen[:] = torch.iinfo(run_to_screen.dtype).max
        self.register_buffer('run_to_screen', run_to_screen)

        # Reserve the parameters at index zero (run and cam) to default values
        self._register_default_uids()

    @property
    def run_registry(self):
        return TensorMap(self._run_registry)

    @property
    def cam_registry(self):
        return TensorMap(self._cam_registry)

    def set_default_run_id(self, run_id):
        self.default_run_id[:] = run_id

    def reset_default_run_id(self):
        self.set_default_run_id(0)

    def _init_embedding(self, buf, mask_name):

        def hook(grad):
            # Important to reference mask directly from module
            mask = getattr(self, mask_name)
            return torch.where(mask, torch.zeros_like(grad), grad)

        embed = nn.Embedding(*buf.shape, _weight=buf)
        embed.weight.requires_grad = True
        # Save handle in case it must be removed later with h.remove()
        embed._hook_handle = embed.weight.register_hook(hook)

        return embed

    def register_run(self, data, aliases={}):

        # Expects data dict loaded from raw run file
        if not (isinstance(data, dict) and 'meta' in data):
            raise TypeError('Run data dict expected')

        # Run UID should be a 32 character hex string (uuid4)
        run_uid_hex = data['uid']
        if not (isinstance(run_uid_hex, str) and len(run_uid_hex) == 32):
            raise TypeError('uuid4 run ID expected')
        run_uid_bytes = uuid.UUID(hex=run_uid_hex).bytes

        # The platform ID produced by the camera thread is the closest
        # thing we currently have for uniquely identifying the camera
        cam_uid_str = data['meta']['platform']['id']

        # The camera UID may be aliased, so resolve that now. We don't want
        # the various aliases to a camera to point to different IDs.
        cam_uid_str = aliases.get(cam_uid_str, cam_uid_str)

        # Convert to fixed-length byte string
        cam_uid_bytes = get_cam_uid_hash(cam_uid_str)

        return self._register_uids(run_uid_bytes, cam_uid_bytes)

    def _register_uids(self, run_uid_bytes, cam_uid_bytes):

        # Register the run UID with the module
        assert len(run_uid_bytes) == 16
        run_id = self.run_registry.register(run_uid_bytes)

        # Register the camera UID with the module
        assert len(cam_uid_bytes) == 32
        cam_id = self.cam_registry.register(cam_uid_bytes)

        # Update run-to-camera mapping
        self.run_to_cam[run_id] = cam_id

        # Update run-to-screen mapping with default identity mapping,
        # i.e. the run ID maps to itself. This can be updated in later steps
        # depending on whether each run's camera is fixed or not.
        self.run_to_screen[run_id] = run_id

        return run_id, cam_id

    def _register_default_uids(self):
        run_id, cam_id = self._register_uids(
            DEFAULT_RUN_UID_BYTES, DEFAULT_CAM_UID_BYTES)
        with torch.no_grad():
            self.cam_fov_fixed[cam_id, 0] = True
        return run_id, cam_id

    def _config_cam_fov(self, cam_id, spec):
        # Set camera field of view value (assuming 640x480 image dims)
        fov = spec.get('fov', {}).get('640x480', None)
        with torch.no_grad():
            if fov:
                _, fov_y = fov
                value = fov_to_embed(np.deg2rad(fov_y))
                self.cam_fov.weight[cam_id, 0] = value
            self.cam_fov_fixed[cam_id, 0] = bool(fov)

    def _config_screen_eqn(self, cam_id, spec):
        # Make sure all runs sharing a *fixed* camera point to the same
        # learnable screen parameters
        fixed = spec.get('fixed', False)
        if fixed:
            # Find all runs with matching camera ID
            run_ids = torch.argwhere(self.run_to_cam == cam_id).squeeze(1)
            # Reassign the runs to point to the "first occurance" run ID,
            # serving as a suitable proxy for screen ID 
            self.run_to_screen[run_ids] = run_ids[0].to(self.run_to_screen.dtype)  # noqa: E501

    def configure(self, raw_data, camera_specs=None):
        """
        Configure run and camera embeddings and lookup tables.
        Can be run more than once with different run data.
        """

        # Read known camera specs from built-in JSON file
        if camera_specs is None:
            camera_specs = get_camera_specs()

        # Build camera alias dictionary (alias --> true name)
        aliases = dict()
        for cam_uid, spec in camera_specs.items():
            for uid in (spec.get('aliases') or []):
                aliases[uid] = cam_uid

        # Register all runs and cameras present in the raw data
        id_arr = []
        for d in raw_data:
            run_id, cam_id = self.register_run(d, aliases=aliases)
            id_arr.append((run_id, cam_id))

        # Save known camera parameters into the embeddings
        for cam_uid, spec in camera_specs.items():

            # Find corresponding cam_id
            cam_uid_bytes = get_cam_uid_hash(cam_uid)
            assert len(cam_uid_bytes) == 32
            try:
                cam_id = self.cam_registry.find(cam_uid_bytes)
            except ValueError:
                continue

            # Update embeddings
            self._config_cam_fov(cam_id, spec)
            self._config_screen_eqn(cam_id, spec)

        return id_arr

    def apply_camera_adjustments(self, transforms, run_ids):

        # Get camera FOV params for each batch item
        fov = self.cam_fov(self.run_to_cam[run_ids]).squeeze(1)
        fov = embed_to_fov(fov)

        # Adjust distances to respect the camera FOV
        T = adjust_transform_mat(transforms, fov)

        # Fix orientation issue caused by camera perspective
        T = fix_orientation(T)

        # TODO: Learn a scaler value for each camera (similar to FOV) that
        # can slightly adjust the "strength" of the orientation fix.

        return T

    def project_to_screen(self, pos, ori, run_ids):

        # Get screen params for each batch item
        params = self.screen_eqn(self.run_to_screen[run_ids])
        assert params.shape[1] == 9
        normal = params[:, :2]
        origin = params[:, 2:3]
        affine = params[:, 3:]

        # Restrict ranges
        normal = self.screen_normal_range(normal)
        origin = self.screen_origin_range(origin)

        # Pad screen normal and origin with fixed values
        normal = nn.functional.pad(normal, (0, 1), value=-1)  # z=-1
        origin = nn.functional.pad(origin, (2, 0), value=0)  # x=0, y=0

        # Project point onto screen
        screen = self.screen_projector(origin, normal, pos, ori)

        # TODO: verify that A defaults to identity

        # Final affine transform
        A = affine[:, :4].reshape(-1, 2, 2)
        b = affine[:, 4:].unsqueeze(1)
        screen = screen @ A + b

        return screen


class EyeGazeRegularizer(nn.Module):

    def __init__(self):
        super().__init__()
        self.cos_sim = torch.nn.CosineSimilarity(dim=1)

    def forward(self, outputs, targets):

        # Get x-y components of canonical eye orientations: [batch, eyes, xy]
        eyes = outputs['canon_eyes_ori']
        assert eyes.shape[1:] == (4, 2)
        eyes = eyes[:, :2]  # drop z, w columns

        # Put target x-y values in second dim
        targets = targets.transpose(1, 2)
        assert targets.shape[1:] == (2, 1)

        # Center x-y coords around center
        eyes = eyes - eyes.mean(0, keepdim=True)
        targets = targets - targets.mean(0, keepdim=True)

        # Note that the targets are in centimeters and positioned relative to
        # the physical screen's top-left corner. Consequently, as the vertical
        # screen coord (y) increases in value, we'd expect the eyes to be
        # pointing more downward (i.e. more negative value in world space).
        # Thus, we need to flip the sign of one of the y-coords.
        targets = targets * torch.tensor([1, -1], device=targets.device)

        # Cosine similarity between eye orientation and the target coords
        sim = self.cos_sim(eyes, targets)

        # Only punish when eye gaze is flipped/reversed relative to targets
        loss = torch.where(sim < 0, -sim, 0)
        loss = loss.mean()

        return loss


class AccLoss(nn.Module):

    def __init__(self, alpha=0.1, beta=1):
        super().__init__()
        self.alpha = alpha
        self.beta = beta
        self.gaze_reg = EyeGazeRegularizer()

    def forward(self, outputs, data=None, cache={}, **kwargs):

        # 3 columns of screen coords (left eye, right eye, head)
        screen = outputs['screen']
        assert screen.shape[1:] == (3, 2)

        # Make target broadcastable
        targets = data['targets'].unsqueeze(1)

        # Compute L1 error
        # TODO: enable optional L2
        err = (screen - targets).abs()

        # Primary loss is mean error of eyes
        loss = err[:, :2].mean()

        # Additional regularization when training
        if kwargs['train']:

            # Use head error as regularizer
            head_reg = self.alpha * err[:, 2].mean()
            cache['head_reg'] = head_reg

            # Add gaze regularizer
            gaze_reg = self.beta * self.gaze_reg(outputs, targets)
            cache['gaze_reg'] = gaze_reg

            loss = loss + head_reg + gaze_reg

        return loss


class SoftClamp(nn.Module):

    def __init__(self, min_, max_, temp=1):
        super().__init__()
        assert min_ <= max_
        self.register_buffer('a', max_ - min_)
        self.register_buffer('b', min_)

        # Optional temperature to facilitate slower or faster learning.
        # Larger temps will flatten the sigmoid, slowing down learning.
        assert temp > 0
        self.register_buffer('temp', temp)

    def forward(self, x):
        return torch.sigmoid(x / self.temp) * self.a + self.b


class SoftGrid2D(nn.Module):

    def __init__(self, modes=3, temp=5, **kwargs):
        super().__init__()

        self.modes = modes
        self.temp = temp
        self.norm = nn.BatchNorm1d(2, affine=False, momentum=0.01)
        self.coef = nn.parameter.Parameter(torch.randn(6, 2*modes))
        self.softmax = torch.nn.Softmax(dim=2)

    def forward(self, points):
        assert points.ndim == 2 and points.shape[1] == 2

        # Center points on the unit normal
        points = self.norm(points)

        # Create polynomial variable parts
        x, y = points[:, 0], points[:, 1]
        p = torch.stack([x**2, y**2, x*y, x, y, torch.ones_like(x)], 1)

        # Evaluate polynomial for each mode
        modes = (p @ self.coef).reshape(-1, 2, self.modes)

        # Convert to logits that sum to one with softmax. The higher the
        # temperature, the more the modes will "bleed into" each other.
        logits = self.softmax(modes / self.temp)

        # TODO: temp not needed here

        return logits


class IrisDeltaProcessor(nn.Module):

    """
    Extract relative iris positions from from facial landmarks.
    """
    
    def __init__(self):
        super().__init__()

        # Screen coords have origin at top left corner of screen,
        # effectively flipping the y-axis. To preserve the right-hand
        # rule, we need to rotate the points around the x-axis to
        # get the points into the same orientation as the canonical
        # face model. In other words, we must reverse the y and z
        # coordinates.
        A = torch.diag(torch.tensor([1, -1, -1, 1], dtype=torch.float))
        self.register_buffer('A', A)
        
        # Also, in the virtual 3D space, the camera is centered at the
        # origin, so we need to adjust the point cloud coords such that
        # the z-axis passes straight through the center of the image.
        b = torch.tensor([-0.5, 0.5, 0., 0.], dtype=torch.float)
        self.register_buffer('b', b)

        # Indices for extracting subset of landmarks related to eyes
        indices = torch.tensor(
            EYE_LANDMARKS_LEFT + EYE_LANDMARKS_RIGHT, dtype=torch.int)
        self.register_buffer('indices', indices)

    def reorient_landmarks(self, X, Ti):
        """
        Re-orient the facial landmarks so that they are aligned in the
        x-y plane. Note that this operation does NOT map the landmarks to the
        canonical face. It simply puts the landmarks into a familiar up-down,
        left-right context. Recall that landmarks are in normalized to a unit
        image, x ∈ [0,1] and y ∈ [0,1].
        """
        assert Ti.ndim == 3
        X = X @ self.A + self.b
        X = X @ Ti.transpose(1, 2)
        return X

    def get_iris_delta(self, X):
        """
        Use inner and outer corners of eyes to anchor the iris coordinates.
        Return the normalized iris x-y position relative to the whole eye.
        """
        assert X.shape[1:] == (13, 2)
        iris = X[:, :5].mean(1)
        corners = X[:, 5:].mean(1)
        return iris - corners

    def forward(self, landmarks, Ti):

        # Extract all eye landmarks
        assert landmarks.shape[1:] == (478, 3)
        X = landmarks[:, self.indices]

        # Add 4th axis (w)
        X = F.pad(X, (0, 1), value=1)

        # Re-orient landmarks to the x-y plane
        X = self.reorient_landmarks(X, Ti)

        # Drop z and w axes
        X = X[:, :, :2]

        # Compute iris deltas
        L = self.get_iris_delta(X[:, :13])  # left
        R = self.get_iris_delta(X[:, 13:])  # right

        # Flip the x-delta for the right eye
        # TODO: is this right?
        R[:, 0] *= -1

        return L, R


class HeadTiltProcessor(nn.Module):

    """
    Compute angles representing how the head is tilted in relation to the
    camera for each eye. The mirror effect of the eyes is removed.

    Note that the transformation matrix used by the calculation does not need
    to be adjusted for positioning, FOV, etc. The angles need to be in
    relation to the camera, not the screen.
    """

    def head_normal(self, Ti):
        """
        Compute the vector from the head to the camera in relation to canonical
        face space. This data represents which portion of the head is directly
        facing the camera. As it happens, this vector can be computed simply by
        taking the 4th column of the inverse of the transformation matrix.

        """
        # Ti = torch.inverse(transforms)
        v = Ti[:, :3, 3]
        return v

    def head_tilt(self, v):
        """
        Compute the vertical and horizontal angles of head tilt from the
        head normal. How to interpret:

            ax > 0 implies head facing right (camera sees more of left side)
            ax < 0 implies head facing left (camera sees more of right side)
            ay > 0 implies head facing down (camera sees more of forehead)
            ay < 0 implies head facing up (camera sees more of chin/neck)

        See `eye_encoder` notebook.

        """
        assert v.ndim == 2 and v.shape[1] == 3
        x, y, z = v.T
        assert torch.all(z > 0)
        ax = torch.atan(x / z)
        ay = torch.atan(y / z)
        return torch.stack([ax, ay], 1)

    def forward(self, Ti):

        # Compute angles representing head tilt. These angles are in relation
        # to the canonical face. Flip the x-angle for the right eye.
        v = self.head_normal(Ti)
        L = self.head_tilt(v)
        R = L.clone()
        R[:, 0] *= -1

        return L, R


class GazeProcessor(nn.Module):

    """
    Return eye orientation vectors relative to the canonical face.
    """

    def __init__(
        self,
        hidden_sizes=128,
        activ_type='Sigmoid',
        drop_prob=0.1,
        clamp_temp=100,
    ):
        super().__init__()

        # Determine I/O feature sizes for single eye
        # blendshape_size = 4
        # iris_delta_size = 2
        # eye_ori_size = blendshape_size + iris_delta_size
        # head_tilt_size = 2
        # output_size = 2

        self.dropout = nn.Dropout(drop_prob)
        self.iris_delta_proc = IrisDeltaProcessor()
        self.head_tilt_proc = HeadTiltProcessor()
        self.head_soft_grid = SoftGrid2D()
        self.e_norm = nn.BatchNorm1d(6, affine=True)

        # self.bilinear = torch.nn.Bilinear(
        #     eye_ori_size, head_tilt_size, output_size, bias=True)

        # The internet says that the human eye has these approximate
        # ranges of motion:
        #   Horizontal (adduction and abduction):
        #   45 degrees in each direction from center
        #   Vertical (elevation and depression):
        #   28 degrees upward and 47 degrees downward
        # We use these angles to inform min and max x-y components of the
        # output gaze orientation vectors.
        self.eye_range_x = SoftClamp(
            torch.tan(torch.deg2rad(torch.tensor(-45))),
            torch.tan(torch.deg2rad(torch.tensor(45))),
            temp=torch.tensor(clamp_temp),
            )
        self.eye_range_y = SoftClamp(
            torch.tan(torch.deg2rad(torch.tensor(-30))),
            torch.tan(torch.deg2rad(torch.tensor(50))),
            temp=torch.tensor(clamp_temp),
            )

    def forward(self, blendshapes, transforms, landmarks):

        # Inverse of the transformation matrix
        Ti = torch.inverse(transforms)

        # Compute angles representing head tilt for each eye
        Hl, Hr = self.head_tilt_proc(Ti)
        H = torch.cat([Hl, Hr], 0)
        H = self.dropout(H)
        H = self.head_soft_grid(H)

        # Compute iris deltas from landmarks
        Dl, Dr = self.iris_delta_proc(landmarks, Ti)

        # Eye blendshapes related to x-y coords:
        #   eyeLookDownLeft
        #   eyeLookDownRight
        #   eyeLookInLeft
        #   eyeLookInRight
        #   eyeLookOutLeft
        #   eyeLookOutRight
        #   eyeLookUpLeft
        #   eyeLookUpRight
        Bl = blendshapes[:, 2:10:2]  # down, in, out, up
        Br = blendshapes[:, 3:10:2]  # down, in, out, up
        Blx, Bly = Bl[:, 1:3], Bl[:, [0, 3]]
        Brx, Bry = Br[:, 1:3], Br[:, [0, 3]]

        # Group same-axis features: [batch, axis, feature]
        Bl = torch.stack([Blx, Bly], 1)
        Br = torch.stack([Brx, Bry], 1)
        El = torch.cat([Bl, Dl.unsqueeze(2)], 2)
        Er = torch.cat([Br, Dr.unsqueeze(2)], 2)

        # Concat eye data along batch dim: [2*batch, axis, feature]
        assert El.shape == Er.shape
        E = torch.cat([El, Er], 0)
        E = self.dropout(E)

        # Normalize eye features (with affine)
        assert E.shape[1:] == (2, 3)
        E = self.e_norm(E.reshape(-1, 6)).reshape(-1, 2, 3)

        # Linearly combine eye features using head logits as coefficients.
        X = (E * H).sum(-1)

        # Note: There's no need to scale or add bias here because the previous
        # affine batchnorm on E already adds equivalent effects.

        # We choose to interpret the gaze values as the x-y components of
        # a 3D vector with z=1 (pointing forward from the canonical face).
        # Given what we know about the typical angular range of the human
        # eye, we can clamp these components to reasonable values.
        X[:, 0] = self.eye_range_x(X[:, 0])
        X[:, 1] = self.eye_range_y(X[:, 1])

        # Add new z and w dimensions (with values z=1 and w=0).
        # Note that by setting w=0, the transformation operation later
        # will not include translation. This is good because gaze is an
        # orientation vector, not a position vector.
        X = nn.functional.pad(X, (0, 2), value=0)
        X[:, 2] = 1

        # De-concat the encoded left and right eye data
        Xl, Xr = torch.chunk(X, 2, dim=0)

        # Un-flip x-axis for right eye before returning
        Xr = Xr.clone()
        Xr[:, 0] *= -1

        # Stack eye orientations into single tensor
        gaze = torch.stack([Xl, Xr], -1)

        return gaze


class CanonicalHeadOrientation(nn.Module):

    """
    Instead of trying to derive the head orientation vector directly from the
    transformation matrix, we instead choose to use the mean eye orientation
    relative to the canonical face as our pre-transform head orientation.
    """

    def __init__(self, bias=0.5):
        super().__init__()
        assert 0 <= bias <= 1
        self.bias = bias

        # Batch norms allow us to conveniently track mean values of the vectors
        self._bn_eye_l = nn.BatchNorm1d(4, affine=False)
        self._bn_eye_r = nn.BatchNorm1d(4, affine=False)

        # TODO: provide a means to manually override the offset

    def forward(self, eyes_ori):

        # Track mean vectors over training steps
        assert eyes_ori.shape[1:] == (4, 2)
        self._bn_eye_l(eyes_ori[:, :, 0])
        self._bn_eye_r(eyes_ori[:, :, 1])

        # Compute head vector as mean of eye vector(s)
        eye_l = self._bn_eye_l.running_mean
        eye_r = self._bn_eye_r.running_mean
        b = self.bias
        head_ori = (1-b) * eye_l + b * eye_r

        return head_ori


class Model(SaveMixin, nn.Module):

    """
    Variational Autoencoder for denoising and extracting eye coordinates.
    """

    DEFAULTS = dict(
        enc_hidden_sizes=128,
        enc_activ_type='SiLU',
        enc_drop_prob=0.1,
        max_runs=100,
        max_cams=100,
        )

    def __init__(self, **kwargs):
        super().__init__()

        # Model parameters
        p = deepcopy(self.DEFAULTS)
        p.update(**kwargs)
        self.model_kwargs = deepcopy(p)

        # Data manager for preparing I/O data for training and eval
        self.data_manager = ModelDataManager(self)

        # Encoder for pulling out x-y coords for each eye
        self.gaze_proc = GazeProcessor(
            hidden_sizes=p['enc_hidden_sizes'],
            activ_type=p['enc_activ_type'],
            drop_prob=p['enc_drop_prob'],
            )

        # Module to track and learn intrinsic params of global system layout
        self.system = SystemIntrinsics(
            max_runs=p['max_runs'],
            max_cams=p['max_cams'],
            )

        # Eye center locations in canonical face space
        eye_centers = torch.tensor([
            [*LEFT_IRIS_CENTER, 1.0],
            [*RIGHT_IRIS_CENTER, 1.0],
            ])
        self.register_buffer('eye_centers', eye_centers)

        self.get_head_ori = CanonicalHeadOrientation()

    def forward(
            self,
            blendshapes=None,
            transforms=None,
            landmarks=None,
            run_ids=None,
            **kwargs):

        # Use default run ID if none are provided
        run_ids = self.system.default_run_id if run_ids is None else run_ids

        # Infer eye gaze orientation relative to canonical face. Note that
        # this operation requires the original tranformation matrices,
        # prior to any camera adjustments.
        canon_eyes_ori = self.gaze_proc(blendshapes, transforms, landmarks)

        # Use the mean eye orientation relative to the canonical face as
        # the head orientation vector.
        canon_head_ori = self.get_head_ori(canon_eyes_ori)

        # Apply camera field-of-view adjustments to transforms
        T = self.system.apply_camera_adjustments(transforms, run_ids)

        # Compute eye and head orientation vectors relative to camera
        eyes_ori = T @ canon_eyes_ori
        head_ori = T @ canon_head_ori

        # Compute positions of the center of the eyes
        eyes_pos = T @ self.eye_centers.T

        # Average the eye positions to get a useful head position
        head_pos = eyes_pos.mean(-1)

        # Drop w dimension
        eyes_pos = eyes_pos[:, :3]
        eyes_ori = eyes_ori[:, :3]
        head_pos = head_pos[:, :3]
        head_ori = head_ori[:, :3]

        # Swap last 2 dims of eye tensors: [batch, eye, vector]
        eyes_pos = eyes_pos.transpose(1, 2)
        eyes_ori = eyes_ori.transpose(1, 2)

        # Apply offset to head orientation. The offset is inferred from the
        # difference between the mean eye and mean head orientations.
        # head_ori = self.adjust_head_ori(head_ori, eyes_ori)

        # Combine positions and orientations into single tensors
        # Resulting shape: [batch, 3 (left_eye, right_eye, head), 3 (vector)]
        pos = torch.cat([eyes_pos, head_pos.unsqueeze(1)], 1)
        ori = torch.cat([eyes_ori, head_ori.unsqueeze(1)], 1)

        # Lastly, project the eyes and head onto the screen plane
        screen = self.system.project_to_screen(pos, ori, run_ids)

        return dict(
            screen=screen,
            eyes_pos=eyes_pos,
            eyes_ori=eyes_ori,
            head_pos=head_pos,
            head_ori=head_ori,
            canon_eyes_ori=canon_eyes_ori,
            canon_head_ori=canon_head_ori,
            )
