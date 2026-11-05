import hashlib
import logging
import numpy as np
import torch
import torch.nn as nn

from eyetek.common import is_hex
from ..camera import create_camera_uid
from ..camera_specs import camera_spec_from_info
from .projector import ScreenProjector
from .run_data import RunData
from .torch import SoftClamp, TensorMap


# Vertical field of view utilized by MediaPipe (in radians)
MEDIAPIPE_FOV = np.deg2rad(63)
MEDIAPIPE_FOV_T = np.tan(MEDIAPIPE_FOV / 2)


# Learned FOV values must be within this range (in radians)
MIN_FOV = np.deg2rad(30)
MAX_FOV = np.deg2rad(160)
DEFAULT_FOV = np.deg2rad(60)


DEFAULT_RUN_UID_BYTES = bytes([255] * 16)  # all bits up
DEFAULT_CAM_UID_BYTES = bytes([255] * 32)  # all bits up


# A run's screen equation before anything is learned about it (see
# SystemIntrinsics.init_parameters for the parameters): the screen plane
# faces the camera and passes through it, and plane coordinates map to
# screen coordinates by mirroring both axes, with no offset. The camera
# looks at the user, so the user's right is the camera's left, and screen
# y points down where camera y points up. Every run starts from this, so
# that the same camera is seeded the same way wherever it's met: in base
# training, in calibration, or unknown at inference.
NEUTRAL_SCREEN_EQN = (0, 0, 0, -1, 0, 0, -1, 0, 0)


logger = logging.getLogger(__name__)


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
    theta = torch.atan(x / z)
    phi = -torch.atan(y / z)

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


# TODO: remove this
class _OldBetterSoftPlus(nn.Softplus):
    def __init__(self, yint=0.5, beta=1.0, threshold=20.0):
        super().__init__(beta=beta, threshold=threshold)
        scale = torch.log(torch.tensor(2.0)) / beta / yint
        self.register_buffer("scale", scale)

    def forward(self, x):
        return super().forward(x * self.scale) / self.scale


def _validate_cam_uid(cam_uid):
    if not is_hex(cam_uid):
        cam_uid = create_camera_uid(id=cam_uid)
    cam_uid = cam_uid.zfill(64)  # TODO: change later
    return cam_uid


def camera_specs_of(run_arr):
    """
    What the runs' recordings say about their cameras (record.json's
    system block, from the settings when recorded), by camera UID: the
    angles of view per frame size ("640x480": [horizontal, vertical]), and
    whether it's fixed to the screen (built in). Cameras that a recording
    says nothing about, or older recordings, are left out: their angles are
    learned.
    """
    specs = {}
    for run in run_arr:
        raw = run.raw.data if run.raw is not None else {}
        meta = raw.get("meta") if isinstance(raw, dict) else None
        system = (meta or {}).get("system") or {}
        known = (system.get("cameras") or {}).get(run.camera_uid)
        if not known:
            continue
        specs.setdefault(run.camera_uid, {}).update(
            camera_spec_from_info(known)
        )
    return specs


def merge_camera_specs(*spec_dicts):
    """
    Camera specs from several sources, later ones overriding earlier ones
    (per angle-of-view resolution), by normalized camera UID. Keys may be
    hex UIDs or the identifying strings of older recordings.
    """
    merged = {}
    for specs in spec_dicts:
        for cam_uid, spec in (specs or {}).items():
            target = merged.setdefault(_validate_cam_uid(cam_uid), {})
            for key, value in spec.items():
                if key == "fov":
                    target.setdefault("fov", {}).update(value)
                else:
                    target[key] = value
    return merged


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
        if max_runs is None and hasattr(self, "_run_registry"):
            max_runs = len(self._run_registry)
        if max_cams is None and hasattr(self, "_cam_registry"):
            max_cams = len(self._cam_registry)
        if not (max_runs and max_cams):
            raise ValueError("Valid max_runs and max_cams values required")

        # Byte buffer for storing how unique run identifiers (strings) map
        # to integer IDs (run_id). This is populated during data loading
        # prior to training.
        _run_registry = torch.zeros((max_runs, 16), dtype=torch.uint8)
        self.register_buffer("_run_registry", _run_registry)
        self.register_buffer("_run_registry", _run_registry)
        self.register_buffer("_run_registry", _run_registry)

        # Byte buffer for storing how unique camera identifiers (strings)
        # map to integer IDs (cam_id). This is populated during data loading
        # prior to training by taking the sha256 hash of the camera's ID.
        _cam_registry = torch.zeros((max_cams, 32), dtype=torch.uint8)
        self.register_buffer("_cam_registry", _cam_registry)

        # The default run_id to use when no run_ids are provided. This is
        # useful during inferencing on a calibrated model for which the system
        # is expected to always be the same and we don't care about runs.
        # In such a case, just set the default to a representative run from
        # the cumulative training.
        default_run_id = torch.zeros(1, dtype=torch.int32)
        self.register_buffer("default_run_id", default_run_id)

        # Mapping from each run to its camera (as a unique index)
        run_to_cam = torch.empty(max_runs, dtype=torch.int32)
        run_to_cam[:] = torch.iinfo(run_to_cam.dtype).max
        self.register_buffer("run_to_cam", run_to_cam)

        # We should be able to safely assume that a camera's field of view
        # (FOV) will always be the same, regardless of with which run the
        # camera is associated. Thus the FOV can be made dependent on the
        # camera ID.
        cam_fov = torch.zeros((max_cams, 1), dtype=torch.float32)
        cam_fov[:] = fov_to_embed(DEFAULT_FOV)

        # Boolean masks indicate which entries are known a priori and should
        # remain fixed (True) and which entries must be learned (False)
        cam_fov_fixed = torch.zeros_like(cam_fov, dtype=bool)
        self.register_buffer("cam_fov_fixed", cam_fov_fixed)

        # Register masked embeddings
        self.cam_fov = self._init_embedding(cam_fov, "cam_fov_fixed")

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
        screen_eqn = torch.zeros((max_runs, 3 + 6), dtype=torch.float32)
        screen_eqn[:] = torch.tensor(NEUTRAL_SCREEN_EQN, dtype=torch.float32)
        self.screen_eqn = nn.Embedding(*screen_eqn.shape, _weight=screen_eqn)

        # Mapping from each run to an ID representing its screen. The screen
        # ID acts as proxy between the runs and the screen params, permitting
        # us to *optionally* share a single set of learnable screen equation
        # parameters across multiple runs (i.e. when the runs all use the same
        # fixed-position camera).
        run_to_screen = torch.empty(max_runs, dtype=torch.int32)
        run_to_screen[:] = torch.iinfo(run_to_screen.dtype).max
        self.register_buffer("run_to_screen", run_to_screen)

        # Reserve the parameters at index zero (run and cam) to default values
        self._register_default_uids()

    @property
    def run_registry(self):
        return TensorMap(self._run_registry)

    @property
    def cam_registry(self):
        return TensorMap(self._cam_registry)

    def set_default_run_id(self, run_id):
        self.default_run_id[:] = int(run_id)

    def get_cam_id_from_uid(self, camera_uid):
        """The camera's ID; raises ValueError if the model doesn't know it."""
        if not is_hex(camera_uid):
            raise TypeError("hex string expected")
        cam_uid_hex = _validate_cam_uid(camera_uid)
        cam_uid_bytes = bytes.fromhex(cam_uid_hex)
        return self.cam_registry.find(cam_uid_bytes)

    def run_ids_of_camera(self, camera_uid):
        """The camera's runs, oldest first (empty if the model has none)."""
        try:
            cam_id = self.get_cam_id_from_uid(camera_uid)
        except ValueError:
            return []
        run_ids = torch.nonzero(self.run_to_cam == cam_id).flatten()
        return [int(i) for i in run_ids]

    def run_id_for_camera(self, camera_uid):
        """The camera's newest run, or None if the model has none."""
        run_ids = self.run_ids_of_camera(camera_uid)
        return run_ids[-1] if run_ids else None

    def is_untrained_run(self, run_id):
        """
        Whether a run's screen equation was never trained nor seeded: all
        zeros, as a run registered by an Eyetek before 0.9 was left when
        training went through the default run instead.
        """
        screen_id = self.run_to_screen[run_id]
        return bool(torch.all(self.screen_eqn.weight[screen_id] == 0))

    def resolve_camera_run(self, camera_uid, spec=None):
        """
        The run to infer a camera's frames with: the camera's newest run;
        the default run when that run was never trained (a calibration
        made before runs were routed per camera trained the default run
        instead); or, for a camera the model doesn't know, a new run
        seeded with the neutral screen equation, with the angle of view
        from `spec` if given (see camera_specs_of), else learned. The
        model changes in memory only.
        """
        run_id = self.run_id_for_camera(camera_uid)
        if run_id is not None:
            if self.is_untrained_run(run_id):
                logger.warning(
                    "Camera %s's run %i was never trained (a calibration "
                    "from before Eyetek 0.9?); using the default run",
                    camera_uid,
                    run_id,
                )
                return int(self.default_run_id)
            return run_id
        cam_uid_bytes = bytes.fromhex(_validate_cam_uid(camera_uid))
        run_uid_bytes = hashlib.sha256(b"camera:" + cam_uid_bytes).digest()
        run_id, cam_id = self._register_uids(run_uid_bytes[:16], cam_uid_bytes)
        if spec:
            self._config_cam_fov(cam_id, spec)
        logger.info(
            "Camera %s is unknown to the model; seeded run %i for it",
            camera_uid,
            run_id,
        )
        return run_id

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

    def register_run(self, run, aliases={}):

        # Expects data dict loaded from raw run file
        if not isinstance(run, RunData):
            raise TypeError("RunData object expected")

        # Run UID should be a 32 character hex string (uuid4)
        run_uid_hex = run.run_uid
        if not (is_hex(run_uid_hex) and len(run_uid_hex) == 32):
            raise TypeError("32-char hex string expected")
        run_uid_bytes = bytes.fromhex(run_uid_hex)

        # The platform ID produced by the camera thread is the closest
        # thing we currently have for uniquely identifying the camera
        cam_uid_hex = run.camera_uid
        if not is_hex(cam_uid_hex):
            raise TypeError("hex string expected")
        cam_uid_hex = _validate_cam_uid(cam_uid_hex)

        # The camera UID may be aliased, so resolve that now. We don't want
        # the various aliases to a camera to point to different IDs.
        cam_uid_hex = aliases.get(cam_uid_hex, cam_uid_hex)

        # Convert to byte string
        cam_uid_bytes = bytes.fromhex(cam_uid_hex)

        return self._register_uids(run_uid_bytes, cam_uid_bytes)

    def _register_uids(self, run_uid_bytes, cam_uid_bytes):

        # Register the run UID with the module
        assert len(run_uid_bytes) == 16
        run_registry = self.run_registry
        new_run = not run_registry.contains(run_uid_bytes)
        run_id = run_registry.register(run_uid_bytes)

        # Register the camera UID with the module
        # TODO: change to 16 bytes
        assert len(cam_uid_bytes) == 32
        cam_registry = self.cam_registry
        new_cam = not cam_registry.contains(cam_uid_bytes)
        cam_id = cam_registry.register(cam_uid_bytes)

        # Update run-to-camera mapping
        self.run_to_cam[run_id] = cam_id

        # Update run-to-screen mapping with default identity mapping,
        # i.e. the run ID maps to itself. This can be updated in later steps
        # depending on whether each run's camera is fixed or not.
        self.run_to_screen[run_id] = run_id

        # Seed what's new. A loaded model's free rows hold whatever its
        # file did (zeros, in the base model), so this can't be left to
        # init_parameters.
        with torch.no_grad():
            if new_run:
                self.screen_eqn.weight[run_id] = torch.tensor(
                    NEUTRAL_SCREEN_EQN, dtype=self.screen_eqn.weight.dtype
                )
            if new_cam:
                self.cam_fov.weight[cam_id, 0] = fov_to_embed(DEFAULT_FOV)
                self.cam_fov_fixed[cam_id, 0] = False

        return run_id, cam_id

    def _register_default_uids(self):
        run_id, cam_id = self._register_uids(
            DEFAULT_RUN_UID_BYTES, DEFAULT_CAM_UID_BYTES
        )
        with torch.no_grad():
            self.cam_fov_fixed[cam_id, 0] = True
        return run_id, cam_id

    def _config_cam_fov(self, cam_id, spec):
        # Set camera field of view value (assuming 640x480 image dims)
        fov = spec.get("fov", {}).get("640x480", None)
        with torch.no_grad():
            if fov:
                _, fov_y = fov
                value = fov_to_embed(np.deg2rad(fov_y))
                self.cam_fov.weight[cam_id, 0] = value
            self.cam_fov_fixed[cam_id, 0] = bool(fov)

    def _config_screen_eqn(self, cam_id, spec):
        # Make sure all runs sharing a *fixed* camera point to the same
        # learnable screen parameters
        fixed = spec.get("fixed", False)
        if fixed:
            # Find all runs with matching camera ID
            run_ids = torch.argwhere(self.run_to_cam == cam_id).squeeze(1)
            # Reassign the runs to point to the "first occurance" run ID,
            # serving as a suitable proxy for screen ID
            self.run_to_screen[run_ids] = run_ids[0].to(
                self.run_to_screen.dtype
            )

    def configure(self, run_arr, camera_specs=None):
        """
        Configure run and camera embeddings and lookup tables.
        Can be run more than once with different run data.

        The cameras are described by what their recordings say about them
        (camera_specs_of), overridden by `camera_specs` if given: per
        camera UID (or an older recording's identifying string), "fov"
        ({"640x480": [horizontal, vertical]} degrees, fixing the angle of
        view), "fixed" (built into the screen: its runs share one screen
        equation) and "aliases" (other UIDs of the same camera).
        """

        # What the recordings say about their cameras, and the overrides
        camera_specs = merge_camera_specs(
            camera_specs_of(run_arr), camera_specs
        )

        # Build camera alias dictionary (alias --> true name)
        aliases = dict()
        for cam_uid, spec in camera_specs.items():
            cam_uid_hex = _validate_cam_uid(cam_uid)
            for uid in spec.get("aliases") or []:
                uid = _validate_cam_uid(uid)
                aliases[uid] = cam_uid_hex

        # Register all runs and cameras present in the raw data
        id_arr = []
        for run in run_arr:
            run_id, cam_id = self.register_run(run, aliases=aliases)
            id_arr.append((run_id, cam_id))

        # Save known camera parameters into the embeddings
        for cam_uid, spec in camera_specs.items():
            # Find corresponding cam_id
            cam_uid_hex = _validate_cam_uid(cam_uid)
            cam_uid_bytes = bytes.fromhex(cam_uid_hex)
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
