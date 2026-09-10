import torch
import torch.nn as nn
import torch.nn.functional as F

from copy import deepcopy

from ..assets import get_base_model_path

from .intrinsics import SystemIntrinsics
from .data_manager import ModelDataManager
from .torch import SaveMixin, SoftClamp


# The two eye centers of the canonical face.
LEFT_IRIS_CENTER = [3.181751, 2.635786, 3.826339]  # landmark 473
RIGHT_IRIS_CENTER = [-3.18175, 2.635786, 3.826339]  # landmark 468


# Face landmark indices from mediapipe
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
    path = path if path else get_base_model_path()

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
    model, data = model_cls.load(path, *args, device=device, **kwargs)
    model.eval()

    # Optionally include extra data
    if return_data:
        return model, data

    return model


class EyeGazeRegularizer(nn.Module):

    def __init__(self):
        super().__init__()
        self.cos_sim = torch.nn.CosineSimilarity(dim=1)

    def forward(self, outputs, targets):

        # Get x-y components of canonical eye orientations: [batch, eyes, xy]
        eyes = outputs['canon_eyes_ori']
        eyes = eyes.transpose(1, 2)  # TODO: remove need for this
        assert eyes.shape[1:] == (3, 2)
        eyes = eyes[:, :2]  # drop z column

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
        # TODO: use BetterSoftPlus to ensure positive z?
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
        assert blendshapes.shape[-1] == 14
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

    NOTE: The way head orientation is computed means that the same head-eye
    orientational relationship is shared between all individuals. This may not
    be strictly desirable in the long run, but for now is presumed to be okay.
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

        # Preserve batch dimension
        head_ori = head_ori.repeat(eyes_ori.shape[0], 1)
        assert head_ori.shape[:] == (len(eyes_ori), 4)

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
        head_ori = (T @ canon_head_ori.unsqueeze(2)).squeeze(2)

        # TODO: keep tensor dimensions consistent: batch, source, vector

        # Compute positions of the center of the eyes
        eyes_pos = T @ self.eye_centers.T

        # Average the eye positions to get a useful head position
        head_pos = eyes_pos.mean(-1)

        # Drop w dimension
        eyes_pos = eyes_pos[:, :3]
        eyes_ori = eyes_ori[:, :3]
        head_pos = head_pos[:, :3]
        head_ori = head_ori[:, :3]
        canon_eyes_ori = canon_eyes_ori[:, :3]
        canon_head_ori = canon_head_ori[:, :3]

        # Swap last 2 dims of eye tensors: [batch, eye, vector]
        eyes_pos = eyes_pos.transpose(1, 2)
        eyes_ori = eyes_ori.transpose(1, 2)
        canon_eyes_ori = canon_eyes_ori.transpose(1, 2)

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
