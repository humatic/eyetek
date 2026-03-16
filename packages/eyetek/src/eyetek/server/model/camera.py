import numpy as np
import rich  # noqa: F401
import torch

from torch import nn

from ..utils import get_camera_specs

from .data import IdxLookup


# Vertical field of view utilized by MediaPipe (in radians)
MEDIAPIPE_FOV = np.deg2rad(63)
MEDIAPIPE_FOV_T = np.tan(MEDIAPIPE_FOV / 2)


# Learned FOV values must be within this range (in radians)
MIN_FOV = np.deg2rad(30)
MAX_FOV = np.deg2rad(160)
# MID_FOV = (MAX_FOV - MIN_FOV) / 2
DEFAULT_FOV = np.deg2rad(60)


def fov_to_embed(fov):
    fov = torch.tensor(fov, dtype=torch.float32)
    return torch.atanh((2 * (fov - MIN_FOV) / (MAX_FOV - MIN_FOV)) - 1)


def embed_to_fov(embed):
    # Set to range [MIN_FOV, MAX_FOV]
    fov = MIN_FOV + (MAX_FOV - MIN_FOV) * (torch.tanh(embed) + 1) / 2

    return fov


def get_mediapipe_focal_len(image_height):
    # Return focal length (in pixels) used by MediaPipe given
    # the camera image height (in pixels).
    return image_height / (2 * MEDIAPIPE_FOV_T)


def adjust_transform_mat(transform_mat, true_fov):
    assert transform_mat.ndim == 3
    assert true_fov.ndim == 1
    mat = transform_mat.clone()
    mat[:, 2, 3] *= MEDIAPIPE_FOV_T / torch.tan(true_fov / 2)
    return mat


def fix_orientation(transform_mat):
    """
    The z-axis of the transformation matrix returned by mediapipe is not
    world-absolute. It is dependent on the angle at which the user is
    situated relative to the camera. For example, you could be seated in
    two completely different locations with different head orientations,
    but as long as your facing directly towards the camera, your z-axis
    will be identical. See notebook for solution.
    """

    # TODO: These computations can likely be optimized. For example, compute
    # the sin/cos trig functions of theta and phi directly from (x, y, z).

    batch_size = transform_mat.shape[0]
    x = transform_mat[:, 0, 3]
    y = transform_mat[:, 1, 3]
    z = transform_mat[:, 2, 3]
    theta = torch.atan(x/z)
    phi = -torch.atan(y/z)

    # Precompute sine and cosine values
    sin_t = torch.sin(theta)
    cos_t = torch.cos(theta)
    sin_p = torch.sin(phi)
    cos_p = torch.cos(phi)

    # Ref: https://en.wikipedia.org/wiki/Rotation_matrix
    #
    # The roll matrix. Rotation around the x-axis by φ.
    #
    # [[1, 0,      0,       0],
    #  [0, cos(φ), -sin(φ), 0],
    #  [0, sin(φ), cos(φ),  0],
    #  [0, 0,      0,       1]]
    #
    I = torch.eye(4, device=transform_mat.device).unsqueeze(0)  # noqa: E741
    roll = I.repeat(batch_size, 1, 1)
    roll[:, 1, 1] = cos_p
    roll[:, 1, 2] = -sin_p
    roll[:, 2, 1] = sin_p
    roll[:, 2, 2] = cos_p

    # The pitch matrix. Rotation around the y-axis by θ.
    #
    # [[cos(θ),  0, sin(θ), 0],
    #  [0,       1, 0,      0],
    #  [-sin(θ), 0, cos(θ), 0],
    #  [0,       0, 0,      1]]
    #
    pitch = I.repeat(batch_size, 1, 1)
    pitch[:, 0, 0] = cos_t
    pitch[:, 0, 2] = sin_t
    pitch[:, 2, 0] = -sin_t
    pitch[:, 2, 2] = cos_t

    # Apply rotations
    mat = transform_mat @ pitch @ roll

    return mat


def _hack_camera_uids(cameras, camera_specs):
    # HACK: parts of the cam_uid were unreliable so they were removed
    bad_uids = [
        'ramuh Linux 6.8.0-48-generic x86_64 x86_64 0xc719e3a47568 0 V4L2',
        'ramuh Linux 6.8.0-48-generic x86_64 x86_64 0x9f25387e599c 0 V4L2',
        'ramuh Linux x86_64 x86_64 V4L2',
        ]
    ramuh_uid = next(
        s for s in camera_specs.keys() if s.startswith('ramuh Linux'))
    cameras = {
        k: (ramuh_uid if v in bad_uids else v) for k, v in cameras.items()}
    return cameras


class Camera(nn.Module):

    def __init__(self, cameras=None, camera_specs=None):
        """
        cameras: mapping of run_id (int) to cam_uid (str)
        """
        super().__init__()

        # Quick type validation
        if (
            not isinstance(cameras, dict) and
            all(isinstance(k, int) for k in cameras.keys())
        ):
            raise TypeError('Invalid cameras mapping')

        # Load default camera specs if not provided
        if camera_specs is None:
            rich.print('[red]Warning:[/red] camera specs not provided; loading defaults')  # noqa: E501
            camera_specs = get_camera_specs()

        # HACK: parts of the cam_uid were unreliable so they were removed
        cameras = _hack_camera_uids(cameras, camera_specs)

        # Warn user if camera ID (str) not found in specs
        for cam_id in set(cameras.values()):
            if cam_id not in camera_specs:
                rich.print(f'[red]Warning:[/red] camera specs not found for "{cam_id}"')  # noqa: E501

        # Save params to instance
        self._cameras = cameras
        self._camera_specs = camera_specs

        # Initialize parameters/ buffers
        self._initialize()

    def _initialize(self):

        # Infer maximum number of runs
        max_runs = max(self._cameras.keys()) + 1

        # Create a mapping from each run to its camera (as a unique index)
        cam_lookup = IdxLookup()
        run_to_cam = torch.empty(max_runs, dtype=torch.int32)
        run_to_cam[:] = torch.iinfo(run_to_cam.dtype).max
        for run_id, cam_uid in self._cameras.items():
            run_to_cam[run_id] = cam_lookup[cam_uid]

        # Infer maximum number of cameras
        max_cams = len(cam_lookup)

        # Camera position (and orientation) is only sometimes known a priori.
        # When it isn't known, we must assume that the camera is a external
        # webcam that is free to move around. This means that we cannot rely
        # on the position and orientation staying constant between runs. Thus
        # these parameters are dependent on the run ID. That said, we should
        # be able to safely assume that a camera's field of view (FOV) will
        # always be the same, regardless of with which run the camera is
        # associated. Thus the FOV can be made dependent on the camera ID.
        cam_pos = torch.zeros((max_runs, 3), dtype=torch.float32)
        cam_fov = torch.zeros((max_cams, 1), dtype=torch.float32)
        cam_fov[:] = fov_to_embed(DEFAULT_FOV)

        # Boolean masks indicate which entries are known a priori and should
        # remain fixed (True) and which entries must be learned (False)
        cam_pos_fixed = torch.zeros_like(cam_pos, dtype=bool)
        cam_fov_fixed = torch.zeros_like(cam_fov, dtype=bool)

        # Read known camera parameters into the embeddings
        for run_id, cam_uid in self._cameras.items():
            specs = self._camera_specs.get(cam_uid)
            if not specs:
                continue

            # Camera position values
            for i, key in enumerate(['pos_x', 'pos_y', 'pos_z']):
                pos = specs.get(key, None)
                if pos is not None:
                    cam_pos[run_id, i] = pos
                    cam_pos_fixed[run_id, i] = True

            # Camera field of view value (assuming 640x480 image dims)
            fov = specs.get('fov', {}).get('640x480', None)
            if fov:
                _, fov_y = fov
                idx = cam_lookup[cam_uid]
                cam_fov[idx, 0] = fov_to_embed(np.deg2rad(fov_y))
                cam_fov_fixed[idx, 0] = True

        # Register buffers and embeddings
        self.register_buffer('run_to_cam', run_to_cam)
        self.register_buffer('cam_pos_fixed', cam_pos_fixed)
        self.register_buffer('cam_fov_fixed', cam_fov_fixed)
        self.cam_pos = self._init_embedding(cam_pos, 'cam_pos_fixed')
        self.cam_fov = self._init_embedding(cam_fov, 'cam_fov_fixed')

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

    def migrate(self, *args, **kwargs):
        """
        Return a new Camera module object with the given parameters.
        Copy learned embeddings from this object wherever possible.
        Migrating is required when retraining and the run_ids have changed.
        Note that incoming camera IDs may or may not have been seen before.
        """

        # Instantiate a fresh module object
        new_mod = type(self)(*args, **kwargs)

        # TODO: copy over learned FOV embeddings from old module
        # rich.print(self._cameras)
        # rich.print(new_mod._cameras)

        return new_mod

    def forward(
            self,
            transforms=None,
            run_ids=None,
            **kwargs):

        # Construct camera matrices for each batch item
        batch_size = transforms.shape[0]
        cam_mat = torch.eye(4, dtype=torch.float32, device=transforms.device)
        cam_mat = cam_mat[None, :, :].repeat(batch_size, 1, 1)

        # Assign camera positions to 4th column. Afterwards, each camera
        # matrix will look like this:
        #   [1, 0, 0, px]
        #   [0, 1, 0, py]
        #   [0, 0, 1, pz]
        #   [0, 0, 0, 1]
        cam_mat[:, :3, 3] = self.cam_pos(run_ids)

        # Get camera FOV params for each batch item
        fov = self.cam_fov(self.run_to_cam[run_ids]).squeeze(1)
        fov = embed_to_fov(fov)

        # Adjust distances to respect the camera FOV
        T = adjust_transform_mat(transforms, fov)

        # Fix orientation issue caused by camera perspective
        T = fix_orientation(T)

        # Adjust the transformation matrix such that it's in relation to the
        # top-left corner of the screen rather than the physical camera
        T = cam_mat @ T

        return T
