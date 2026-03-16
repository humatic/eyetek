import json
import numpy as np
import os
import rich
import threading
import time
import torch
import uuid

from operator import itemgetter

from collections import namedtuple
from contextlib import ExitStack
from copy import deepcopy
from scipy.spatial.transform import Rotation
from torch import nn, optim
from torch.utils.data import DataLoader

from ..assets import get_asset_path
from ..utils import get_finetune_dir, INCH_TO_CM


# Exact midpoint between the two eye centers of the canonical face.
#   468: -3.18175 2.635786 3.826339 (right eye)
#   473: 3.181751 2.635786 3.826339 (left eye)
EYE_CENTER = [0, 2.635786, 3.826339]


# 4x4 transformation matrix to center the canonical face at the eyes
EYE_CENTER_T = [
    [1, 0, 0, -EYE_CENTER[0]],
    [0, 1, 0, -EYE_CENTER[1]],
    [0, 0, 1, -EYE_CENTER[2]],
    [0, 0, 0, 1],
    ]


DEFAULT_CAMERA_LIMITS = {
    'lim_x': 100,                 # cm
    'lim_y': 50,                  # cm
    'lim_z': 10,                  # cm
    'lim_theta': np.deg2rad(45),  # deg
    'lim_phi': np.deg2rad(45),    # deg
    'lim_fov': np.deg2rad(60),    # deg
}

CAMERA_LIMITS = {
    'desktop_0': dict(DEFAULT_CAMERA_LIMITS),
    'laptop_0': {
        'lim_x': 20,
        'lim_y': 20,
        'lim_z': 0.2,
        'lim_theta': np.deg2rad(1),
        'lim_phi': np.deg2rad(1),
        'lim_fov': np.deg2rad(60),
    },
}


# Note the desktop's Logitech C615 Webcam has a 78° diagonal field of view:
# https://www.logitech.com/en-us/products/webcams/c615-webcam.960-000733.html


# Fixed field of view used by MediaPipe (guess)
FOV_AVG = np.deg2rad(80)


class PassThru(nn.Module):

    def __call__(self, x):
        return x


def get_activ_func(name):
    if name.lower() == 'none':
        return PassThru()
    else:
        return getattr(nn, name)()


class SaveMixin:

    @classmethod
    def from_file(cls, model_path, *args, device=None, **kwargs):
        """
        Create a new instance from a state dict loaded from file.
        Also return any additional data from file.
        """

        # Load torch file
        data = torch.load(model_path, map_location=device, weights_only=True)
        model_data = data.pop('model', {})
        model_kwargs = data.pop('kwargs', {})

        # Legacy: some versions kept their model args in a JSON file
        try:
            with open(model_path + '.json', 'r') as f:
                model_kwargs.update(json.load(f))
        except Exception:
            pass

        # Update kwargs with in-code overrides
        model_kwargs.update(kwargs)

        # Instantiate model
        model = cls(*args, **model_kwargs)
        model.load_state_dict(model_data)

        # Send to CPU or GPU
        if device:
            model = model.to(device)

        return model, data

    @classmethod
    def load(cls, *args, **kwargs):
        return cls.from_file(*args, **kwargs)[0]

    def save(self, model_path, save_json=False, **data):
        """
        Save state dict to file.
        """
        data['model'] = self.state_dict()
        if hasattr(self, 'model_kwargs'):
            data['kwargs'] = self.model_kwargs

            # Also save to JSON file for readability
            if save_json:
                with open(model_path + '.json', 'w') as f:
                    json.dump(self.model_kwargs, f, indent=2)

        torch.save(data, model_path)


class VirtualCamera(nn.Module):

    def __init__(
            self,
            cam_list=None,
            max_runs=100,
            max_cams=10,
            init_zeros=False,
            ):
        super().__init__()
        self.runs = self._get_embedding_module(max_runs, 5, init_zeros)
        self.cams = self._get_embedding_module(max_cams, 1, init_zeros)

        # Convert camera list into a lookup table for camera limits
        limits = self._prep_limits(cam_list or [])

        # Ensure the tensor is treated as part of the module
        self.register_buffer('limits', limits)

    def _get_embedding_module(self, embed_size, dim, init_zeros):
        weight = torch.zeros((embed_size, dim)) if init_zeros else None
        return nn.Embedding(embed_size, dim, _weight=weight)

    def _prep_limits(self, cam_list):

        # TODO: Remove this HACK required to load older models
        max_cams = len(cam_list) or self.cams.num_embeddings

        # Initialize array with defaults for all possible camera indices
        limits = [DEFAULT_CAMERA_LIMITS for i in range(max_cams)]

        # Save known cameras
        for i, (cam, j) in enumerate(cam_list):
            assert i == j
            limits[i] = CAMERA_LIMITS.get(cam, DEFAULT_CAMERA_LIMITS)

        # Dicts to lists
        limits = [[
            d['lim_x'],
            d['lim_y'],
            d['lim_z'],
            d['lim_theta'],
            d['lim_phi'],
            d['lim_fov'],
            ] for d in limits]

        # List to tensor
        return torch.tensor(limits)

    def forward(self, run_ids, cam_ids):

        # Get embedded camera adjustments
        batch_size = run_ids.shape[0]
        runs = self.runs(run_ids).reshape(batch_size, -1)
        cams = self.cams(cam_ids).reshape(batch_size, -1)
        embed = torch.cat([runs, cams], 1)

        # Force values to within reasonable limits: val ∈ [-lim, lim]
        limits = self.limits[cam_ids]
        embed = limits * torch.tanh(embed)

        # Split into parts
        shift = embed[:, :3]  # translation vector
        theta = embed[:, 3]  # angle around y-axis
        phi = embed[:, 4]  # angle around x-axis
        fov = embed[:, 5]  # field of view angular diff

        # Precompute sine and cosine values
        sin_t = torch.sin(theta)
        cos_t = torch.cos(theta)
        sin_p = torch.sin(phi)
        cos_p = torch.cos(phi)

        # For any given training run, the camera has an unknown displacement
        # and orientation in relation to the targeting window. Displacement
        # can be accounted for by simply adding a translation vector. But for
        # orientation, we must multiply by roll and pitch rotation matrices
        # (around x-axis and y-axis respectively). We choose not to include a
        # yaw matrix (z-axis) based on the assumption that the cameras will
        # only ever be rotated in the x and y directions.
        #
        # Ref: https://en.wikipedia.org/wiki/Rotation_matrix
        #
        # The roll matrix. Rotation around the x-axis by φ.
        #
        # [[1, 0,      0,       0],
        #  [0, cos(φ), -sin(φ), 0],
        #  [0, sin(φ), cos(φ),  0],
        #  [0, 0,      0,       1]]
        #
        I = torch.eye(4, device=run_ids.device)[None, :, :]  # noqa: E741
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

        # Construct adjustment matrix and insert translation vector
        A = pitch @ roll
        A[:, :3, 3] = shift

        # The camera FOV used by Mediapipe is unknown, but assumed to be
        # somewhere in the 70-80 deg range. Let's say 75 deg. The cameras
        # used by our own system should fall within +/-15 deg of that,
        # so within the 60-90 deg range. The scaling factor is computed:
        #
        #   s = tan(FOV_1 / 2) / tan(FOV_2 / 2)
        #

        # print(np.rad2deg(fov.cpu()))
        # raise

        fov = FOV_AVG + fov
        A[:, 3, 3] = torch.tan(fov / 2) / np.tan(FOV_AVG / 2)

        return A


class PreProcessor(nn.Sequential):

    """
    BatchNorm -> Activation
    """

    def __init__(self, n_feat, activ='Tanh', norm_mo=0.1):
        norm_mo = norm_mo or None  # None -> simple average
        norm = nn.BatchNorm1d(n_feat, momentum=norm_mo)
        activ = get_activ_func(activ)
        super().__init__(norm, activ)


class Processor(nn.Sequential):

    """
    Linear -> Activation -> BatchNorm -> Dropout -> Linear -> BatchNorm

    If `affine=False` then the final BatchNorm does NOT have learnable affine
    parameters, so the final output will have zero mean and standard deviation
    of one.
    """

    def __init__(
            self,
            n_feat,
            hidden,
            n_out,
            affine=True,
            activ='ReLU',
            drop_p=0,
            norm_mo=0.1,
            ):
        norm_mo = norm_mo or None  # None -> simple average
        linear1 = nn.Linear(n_feat, hidden, bias=(activ != 'None'))
        activ = get_activ_func(activ)
        norm1 = nn.BatchNorm1d(hidden, momentum=norm_mo)
        drop = nn.Dropout(p=drop_p)
        # Note that linear bias is unnecessary when the linear layer
        # is followed immediately by a batch-norm layer with affine=True
        linear2 = nn.Linear(hidden, n_out, bias=not affine)
        norm2 = nn.BatchNorm1d(n_out, momentum=norm_mo, affine=affine)
        super().__init__(linear1, activ, norm1, drop, linear2, norm2)


def head_normal(transforms):

    # Compute the vector from the head to the camera in relation to canonical
    # face space. This data represents which portion of the head is directly
    # facing the camera. As it happens, this vector can be computed simply by
    # taking the 4 column of the inverse of the transformation matrix.
    Ti = torch.inverse(transforms)
    p = Ti[:, :3, 3]

    return p


def head_unit_normal(transforms, dist_exp=None):

    # Same as `head_normal` but converts the vector to a unit vector and
    # appends the norm and its inverse as additional variables.
    p = head_normal(transforms)
    n = torch.linalg.vector_norm(p, dim=1, keepdim=True)
    n += 1e-12
    T = p / n

    # TODO: distance probably needs to be adjusted to accommodate the
    # difference in camera perspective (i.e. the FOV ratio, w, from the camera
    # embedding)
    # if dist_exp is None:
    #     arr = [T, n, 1/n]  # Legacy
    # else:
    #     arr = [T, n.pow(dist_exp)]
    # T = torch.cat(arr, dim=1)

    return T


class HeadProcessor(nn.Module):

    def __init__(
            self,
            hidden,
            modes,
            activ='ReLU',
            drop_p=0.3,
            norm_mo=0.1,
            exclude_look=False,
            dist_exp=None,
            ):
        super().__init__()
        self.exclude_look = exclude_look
        self.dist_exp = dist_exp
        num_p = 14
        if self.exclude_look:
            num_p -= 8
        num_t = 5
        num_t -= 1  # TODO: fix dist_exp
        if self.dist_exp:
            num_t -= 1
        n_feat = num_p + num_t
        n_out = 4 * modes
        self.prep_p = PreProcessor(num_p // 2, norm_mo=norm_mo)
        self.prep_t = PreProcessor(num_t, norm_mo=norm_mo)
        self.drop = nn.Dropout(p=drop_p)
        self.proc = Processor(
            n_feat,
            hidden,
            n_out,
            affine=True,
            activ=activ,
            drop_p=drop_p,
            norm_mo=norm_mo,
            )
        self.relu = nn.ReLU()  # for keeping output weights non-negative

    def forward(self, probs, transforms):

        # Concat left and right probabilities together into a single
        # batch using selected columns
        if self.exclude_look:
            L, R = probs.L_other, probs.R_other
        else:
            L, R = probs.L, probs.R
        P = torch.cat([L, R], 0)

        # Pre-process batch of probs and reshape
        P = self.prep_p(P)
        n = probs.batch_size
        L, R = P[:n], P[n:]
        P = torch.cat([L, R], 1)

        # Include minimal information about how the head is positioned in
        # relation to the camera (e.g., facing up, down, left, right, or
        # center). Extract data from transformation matrices and prep.
        H = head_unit_normal(transforms, dist_exp=self.dist_exp)
        H = self.prep_t(H)

        # Concat all input together and process
        X = torch.cat([P, H], 1)
        X = self.drop(X)
        X = self.proc(X)
        X = self.relu(X)

        # Reshape and normalize so each row or weights adds up to 1
        X = X.reshape(X.shape[0], 2, -1)
        X = X / (1e-8 + X.sum(2, keepdim=True))

        return X


class ProbStruct:

    """
    Convenience class to extract different parts of probability tensor.

    Eye and gesture probabilities:

        0 eyeBlinkLeft
        1 eyeBlinkRight
        2 eyeLookDownLeft
        3 eyeLookDownRight
        4 eyeLookInLeft
        5 eyeLookInRight
        6 eyeLookOutLeft
        7 eyeLookOutRight
        8 eyeLookUpLeft
        9 eyeLookUpRight
        10 eyeSquintLeft
        11 eyeSquintRight
        12 eyeWideLeft
        13 eyeWideRight

    """

    def __init__(self, probs):
        self.probs = probs

        # Split left and right
        L = self.probs[:, ::2]  # left
        R = self.probs[:, 1::2]  # right
        self.L, self.R = L, R

        # Only "look" probs
        self.L_look = L[:, 1:5]
        self.R_look = R[:, 1:5]

        # Exclude "look" probs
        self.L_other = torch.cat([L[:, :1], L[:, 5:]], 1)
        self.R_other = torch.cat([R[:, :1], R[:, 5:]], 1)

    @property
    def batch_size(self):
        return self.probs.shape[0]


class EyeProcessor(nn.Module):

    def __init__(self, hidden, modes, activ='ReLU', norm_mo=0.1):
        super().__init__()
        n_feat = 4
        assert modes >= 1
        self.prep = PreProcessor(n_feat, norm_mo=norm_mo)
        kwargs = dict(activ=activ, norm_mo=norm_mo, affine=True)
        self.proc_x = nn.ModuleList([
            Processor(n_feat, hidden, 1, **kwargs) for i in range(modes)])
        self.proc_y = nn.ModuleList([
            Processor(n_feat, hidden, 1, **kwargs) for i in range(modes)])

    def forward(self, probs):

        # Concat left and right eye probabilities together into a single
        # batch of 4 columns (down, in, out, up)
        L = probs.L_look
        R = probs.R_look
        E = torch.cat([L, R], 0)

        # Pre-process batch
        E = self.prep(E)

        # Process x and y coords for all modes
        X = torch.cat([proc(E) for proc in self.proc_x], 1)
        Y = torch.cat([proc(E) for proc in self.proc_y], 1)

        # Split batches into components
        n = probs.batch_size
        Lx, Rx = X[:n], X[n:]
        Ly, Ry = Y[:n], Y[n:]

        # One of the eyes must be mirrored along the x-axis given that
        # the horizontal probabilities are "in" and "out"
        Rx = -Rx

        # Concat left and right eye data into original batch size
        X = torch.cat([Lx, Rx], 1)
        Y = torch.cat([Ly, Ry], 1)

        return X, Y


class ComputeGaze(nn.Module):

    def __init__(self, scale=1, exp=1):
        super().__init__()
        self.scale = scale
        self.exp = exp
        # self._90 = np.deg2rad(90)

        # Vertical additive bias due to difference of natural eye orientation
        # in relation to the canonical face. A horizontal bias shouldn't be
        # necessary given that the face and eyes are symmetric in the x dir.
        self.y_bias = nn.Parameter(torch.zeros(1))

    def forward(self, X, Y, H):

        # Given that the input probabilities are all bounded to the [0, 1]
        # interval, we know the output is also bounded to some learned
        # interval.
        # X = torch.tanh(X)
        # Y = torch.tanh(Y)

        # ang = np.deg2rad(20)
        # X = torch.clamp(X, min=-ang, max=ang)
        # Y = torch.clamp(Y, min=-ang, max=ang)

        # Combine modes to produce final eye angles by using the head
        # positioning values as weights
        X = (H[:, 0] * X).sum(1, keepdim=True)
        Y = (H[:, 1] * Y).sum(1, keepdim=True)

        # Optionally change the distribution shape
        if self.exp != 1:
            X = X.sign() * X.abs().pow(self.exp)
            Y = Y.sign() * Y.abs().pow(self.exp)

        # Scaling is required here for training stability
        X = self.scale * X
        Y = self.scale * Y

        # Convert angular values into cartesian
        # assert -self._90 < X.min() and X.max() < self._90
        # assert -self._90 < Y.min() and Y.max() < self._90
        # X = torch.tan(X)
        # Y = torch.tan(Y)

        # Add vertical bias
        Y = Y + self.y_bias

        # Concat x and y into single gaze matrix
        G = torch.cat([X, Y], 1)

        return G


class EyetekModel(nn.Module, SaveMixin):

    MODEL_ID = os.path.splitext(os.path.basename(__file__))[0]

    DEFAULTS = dict(
        modes=4,
        hidden_e=4,
        activ_e='ReLU',
        hidden_t=24,
        activ_t='ReLU',
        drop_p=0.3,
        norm_mo=0.1,
        gaze_scale=0.01,
        gaze_exp=1,
        exclude_look=False,
        dist_exp=None,
        cam_list=None,
        max_runs=100,
        max_cams=10,
        )

    def __init__(self, **kwargs):
        super().__init__()
        params = deepcopy(self.DEFAULTS)
        params.update(**kwargs)
        self.model_kwargs = params
        self.eye_proc = EyeProcessor(
            params['hidden_e'],
            params['modes'],
            activ=params['activ_e'],
            norm_mo=params['norm_mo'],
            )
        self.head_proc = HeadProcessor(
            params['hidden_t'],
            params['modes'],
            activ=params['activ_t'],
            drop_p=params['drop_p'],
            norm_mo=params['norm_mo'],
            exclude_look=params['exclude_look'],
            dist_exp=params['dist_exp'],
            )
        self.gaze = ComputeGaze(
            scale=params['gaze_scale'],
            exp=params['gaze_exp'],
            )
        self.camera = VirtualCamera(
            params['cam_list'],
            max_runs=params['max_runs'],
            max_cams=params['max_cams'],
            )

    def forward(self, probs, transforms, run_ids, cam_ids):
        """
        probs: eye and gesture probabilities
        transforms: canonical face transformation matrix
        """

        # Process head and eye data
        probs = ProbStruct(probs)
        X, Y = self.eye_proc(probs)
        H = self.head_proc(probs, transforms)

        # Combine data into x-y gaze vector
        gaze = self.gaze(X, Y, H)

        # Add new z and w dimensions (with values z=1 and w=0).
        # Note that by setting w=0, the transformation operation below
        # will not include translation. This is good because gaze is an
        # orientation vector, not a position vector.
        G = nn.functional.pad(gaze, (0, 2), value=0)
        G[:, 2] = 1

        # Adjust the transformation matrix such that the eyes of the
        # canonical face are centered
        D = torch.tensor(EYE_CENTER_T, device=transforms.device)
        T = transforms @ D

        # Retrieve embedded transformation matrix that defines how the
        # virtual camera is positioned relative to the physical camera
        A = self.camera(run_ids, cam_ids)

        # There's the physical camera and there's a virtual camera located
        # at the top left corner of the viewing window. The model is learning
        # the displacement and orientation change between the two. Now to
        # apply the adjustment to the transformation matrix.
        # T = A @ T
        Ai = torch.inverse(A)  # TODO: which is correct? does it matter?
        T = Ai @ T

        # The 4th column of T represents the eyes location in screen space
        P = T[:, :, 3]
        P = P / P[:, [3]]  # divide by w to apply perspective shift

        # The 3rd column of T represents the head orientation (z-axis)
        V = T[:, :, 2]

        # Get gaze orientation in screen space
        G = T @ G[:, :, None]
        G = G.squeeze(2)

        # Drop w dimension
        P = P[:, :3]
        G = G[:, :3]
        V = V[:, :3]

        return {
            'pos': P,
            'eyes_ori': G,
            'head_ori': V,
            'gaze': gaze,
            }


class RegZ(nn.Module):

    """
    Regularize z components. Position should always have a negative z
    component; orientation should always point in the positive z dir.
    """

    def __init__(self, beta=None):
        super().__init__()
        self.beta = 10 if beta is None else beta

    def __call__(self, pos, ori):

        if not self.beta:
            return 0

        # Stack the position and orientation vectors together and normalize
        # to length one. Flip the orientation vectors such that VALID
        # orientations are always pointed in the negative z direction. This
        # way, INVALID vectors for both position and orientation are all
        # pointing in the positive z direction.
        V = torch.cat([pos, -ori], 0)
        n = torch.linalg.vector_norm(V, dim=1, keepdim=True)
        V = V / (n + 1e-12)

        # Extract positive z components (to be penalized)
        z = V[:, [2]]
        z = z[z >= 0]

        # Take mean for loss
        loss = z.sum() / (len(z) + 1)

        return loss * self.beta


class RegRuns(nn.Module):

    """
    Regularize the per-run variance of errors.
    """

    def __init__(self, beta=None):
        super().__init__()
        self.beta = 0.01 if beta is None else beta

    def __call__(self, errors, run_ids):

        if not self.beta:
            return 0

        assert errors.shape == run_ids.shape

        unique_run_ids = torch.unique(run_ids)
        run_errors = [errors[run_ids == id_] for id_ in unique_run_ids]
        run_vars = torch.tensor([
            torch.var(err)
            for err in run_errors
            if len(err) > 1
            ])
        loss = run_vars.mean()

        return loss * self.beta


class RegGaze(nn.Module):

    """
    Regularize the covariance between the gaze vector and errors.
    """

    def __init__(self, beta=None):
        super().__init__()
        self.beta = 5 if beta is None else beta

    def __call__(self, errors, gaze):

        if not self.beta:
            return 0

        assert errors.shape[0] == gaze.shape[0]
        assert errors.shape[1] == 2
        assert gaze.shape[1] == 2

        C = torch.corrcoef(torch.cat([errors, gaze], 1).T)
        loss = C[list(zip(
            (0, 2),  # cov(err.x, gaze.x)
            (0, 3),  # cov(err.x, gaze.y)
            (1, 2),  # cov(err.y, gaze.x)
            (1, 3),  # cov(err.y, gaze.y)
            ))]
        loss = loss.abs().mean()

        return loss * self.beta


class RegTargCorr(nn.Module):

    """
    Regularize the covariance between the target vector and errors.
    """
    pass  # TODO


def get_screen_intersect(pos, ori):

    # Project orientation vector from position onto screen coords (z=0)
    pos_z = pos[:, 2]
    ori_z = ori[:, 2]
    t = (-pos_z / ori_z)[:, None]
    loc = (pos + t * ori)[:, :2]

    return loc


class AccLoss(nn.MSELoss):

    def __init__(
            self,
            order=2,
            beta_z=None,
            beta_runs=None,
            beta_gaze=None,
            ):
        super().__init__()
        assert order in (1, 2)
        reduction = 'none'
        self.lossfunc = (
            nn.L1Loss(reduction=reduction)
            if order == 1 else
            nn.MSELoss(reduction=reduction))
        self.reg_z = RegZ(beta=beta_z)
        self.reg_runs = RegRuns(beta=beta_runs)
        self.reg_gaze = RegGaze(beta=beta_gaze)

    def _get_target_weights(self, targets, run_ids, bin_ids):

        # Convert generic bin indices into unique-per-run bin IDs
        max_bin_count = bin_ids.max() + 1
        run_bin_ids = run_ids * max_bin_count + bin_ids

        # Get target counts per unique-per-run bin
        unique_bin_ids, inv_indices, bin_counts = torch.unique(
            run_bin_ids, return_inverse=True, return_counts=True)
        assert bin_counts.sum() == len(run_ids)

        # Target weights are simply the inverse of the counts. We don't
        # convert the counts into density because that would effectively
        # skew the training in favor of runs with larger training sets.
        bin_weights = 1 / bin_counts
        target_weights = bin_weights[inv_indices]
        # _test_weights = torch.empty(bin_ids.shape, device=bin_ids.device)
        # for j, id_ in enumerate(unique_bin_ids):
        #     _test_weights[run_bin_ids == id_] = bin_weights[j]
        # assert torch.allclose(target_weights, _test_weights)

        # Weights should sum up to one
        target_weights = target_weights / target_weights.sum()

        # !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!

        # Increase the weights of targets farther from the mean
        # TODO: This is wrong. Instead of subtracting targets.mean(0),
        # I need to lookup the center of the screen for the particular run.
        # target_dists = torch.linalg.vector_norm(
        #     targets - targets.mean(0), dim=1) ** 2
        # target_dists += 1  # 1e-8 + target_dists.max() / 2
        # target_dists /= target_dists.sum()
        # target_weights = (target_weights + target_dists) / 2

        return target_weights

    def __call__(self, outputs, targets, bin_ids, model_args):

        # Output consists of position and orientation vectors
        pos = outputs['pos']
        ori = outputs['eyes_ori']
        gaze = outputs['gaze']

        # Extract other useful vars from model args
        run_ids = model_args[2]
        assert run_ids.shape == bin_ids.shape

        # Targets are relative to upper left corner of the screen. This is
        # where we place the virtual camera pointing in the -z direction.
        # Consequently, by the right-hand rule, the horizontal and vertical
        # screen coordinates of the target must be in the negative x and y
        # directions. Therefore, we must negate the targets.
        targets = -targets

        # Compute target weights from target bin distribution
        target_weights = self._get_target_weights(targets, run_ids, bin_ids)

        # Project gaze of eyes onto screen coords
        # pred = get_screen_intersect(pos, ori)
        pred = outputs['eyes']

        # Compute loss
        loss_arr = self.lossfunc(targets, pred)
        assert loss_arr.shape[0] == targets.shape[0]
        loss = (target_weights[:, None] * loss_arr / 2).sum()

        # Regularize z components. Position should always have a negative z
        # component; orientation should always point in the positive z dir.
        reg_1 = self.reg_z(pos, ori)

        # Regularize the per-run variance of errors
        reg_2 = self.reg_runs(loss_arr.mean(1), run_ids)

        # Regularize the covariance between the gaze vector and errors
        reg_3 = self.reg_gaze(loss_arr, gaze)

        # print(loss, reg_1, reg_2, reg_3)
        return loss + reg_1 + reg_2 + reg_3


def random_transform(size, ang_std, shift_std):
    """
    Generate a random 4x4 transformation matrix normally
    distributed around the identity matrix.
    """

    # Sample roll, pitch, and yaw from normal distribution
    angs = np.random.normal(loc=0, scale=ang_std, size=(size, 3))

    # Create a rotation matrix from the sampled Euler angles
    R = Rotation.from_euler('xyz', angs).as_matrix()

    # Generate a random translation vector
    S = np.random.normal(loc=0, scale=shift_std, size=(size, 3))

    # Create the 4x4 transformation matrix
    T = np.tile(np.eye(4, dtype=np.float32), (size, 1, 1))

    # Insert rotation and translation vars
    T[:, :3, :3] = R
    T[:, :3, 3] = S

    return T


class NoiseInjector:

    def __init__(
            self,
            repeat=1,
            scale=1,
            b_std=0.01,
            t_ang_std=0.01,
            t_shift_std=1,
            inc_orig=False,
            ):
        self.repeat = repeat
        self.b_std = scale * b_std
        self.t_ang_std = scale * t_ang_std
        self.t_shift_std = scale * t_shift_std
        self.inc_orig = inc_orig

    def __call__(self, *args):

        # Create multiple copies of the batch with noise injected
        batches = []
        for i in range(self.repeat):
            (blendshapes, transforms), other_args = args[:2], args[2:]
            if self.inc_orig and i == 0:
                # Include the unmodified original as the first batch
                pass
            else:
                # Inject random noise
                blendshapes, transforms = self._add_noise(blendshapes, transforms)  # noqa: E501
            new_args = [blendshapes, transforms, *other_args]
            batches.append(new_args)

        # Concatenate batch versions together into a super batch
        args = [torch.cat(T, 0) for T in zip(*batches)]

        return args

    def _add_noise(self, blendshapes, transforms):

        # Inject normally distributed noise into the blendshapes
        if self.b_std:
            B = torch.normal(0, self.b_std, size=blendshapes.shape)
            blendshapes = blendshapes + B.to(blendshapes.device)
            blendshapes = torch.clamp(blendshapes, min=0, max=1)

        # Inject normally distributed noise into the transformation matrices
        if self.t_ang_std or self.t_shift_std:
            size = transforms.shape[0]
            T = random_transform(size, self.t_ang_std, self.t_shift_std)
            T = torch.tensor(T, device=transforms.device)
            transforms = transforms @ T

        return blendshapes, transforms


StepResult = namedtuple('StepResult', [
    'loss',
    'outputs',
    'targets',
    ])


def generic_epoch(
        model,
        optimizer,
        criterion,
        loader,
        train=False,
        n_steps=None,
        noise=None,
        device=None,
        ):

    # Optionally limit the number of steps, otherwise exhaust the loader
    n_steps = len(loader) if n_steps is None else n_steps
    if len(loader) < n_steps:
        raise ValueError('Insufficient data')

    # Put model into appropriate mode
    if train:
        # Training mode
        model.train()
        optimizer.zero_grad()
    else:
        # Evaluation/ validation/ testing mode
        model.eval()

    # Enter different contexts dynamically with ExitStack
    with ExitStack() as stack:

        # Disable gradient tracking if not training
        if not train:
            stack.enter_context(torch.no_grad())

        # Iterate through mini-batches
        for step, item in zip(range(n_steps), loader):

            # Unpack item
            targets, landmarks, blendshapes, transforms, run_ids, cam_ids, bin_ids = item[:7]  # noqa: E501
            model_args = [blendshapes, transforms, run_ids, cam_ids]

            # Send batch data to device if provided
            if device:
                model_args = [arg.to(device) for arg in model_args]
                targets = targets.to(device)
                bin_ids = bin_ids.to(device)

            # Optionally inject noise into input
            if noise:

                # Note: supplying targets as well just to leverage the
                # batch repetition mechanism
                new_args = noise(*model_args, targets, bin_ids)
                model_args = new_args[:-2]
                targets = new_args[-2]
                bin_ids = new_args[-1]

            # Forward pass
            outputs = model(*model_args)
            loss = criterion(outputs, targets, bin_ids, model_args)

            # Backward pass
            if train:
                loss.backward()
                optimizer.step()
                optimizer.zero_grad()

            # Yield loss
            outputs = {k: v.detach() for k, v in outputs.items()}
            yield StepResult(
                loss=loss.detach(),
                outputs=outputs,
                targets=targets,
                )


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


class RunInfo:

    """
    Basically a lookup table that can be used to retrieve arbitrary data
    related to specific runs.
    """

    def __init__(self):
        self._meta = {}
        self._run_lookup = IdxLookup()  # run (uuid) -> run (int)
        self._cam_lookup = IdxLookup()  # platform (str) -> camera (int)
        self._run_to_cam = {}  # run (int) -> camera (int)
        self._compiled = False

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
        plat_id = meta['platform']['id']
        cam_id = self._cam_lookup[plat_id]
        self._run_to_cam[run_id] = cam_id

        return run_id

    def compile(self):
        self._compiled = True

        # Turn run-to-camera map into a tensor
        x = torch.empty(len(self._run_lookup), dtype=int)
        x[:] = -1
        for run_id, cam_id in self._run_to_cam.items():
            x[run_id] = cam_id
        self._run_to_cam = x

    def get_camera_ids(self, run_ids):
        return self._run_to_cam[run_ids]

    def get_screen_dims(self, run_ids):
        pass

    def get_target_weights(self, run_ids, bin_ids):
        pass


class Database:

    def __init__(self, *paths, target_bin_count=10):
        self._data_paths = self._validate_paths(paths)
        self._target_bin_count = target_bin_count
        self.run_info = RunInfo()
        self._raw_data = None

    def _validate_paths(self, paths):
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

    def _load_raw_data(self):

        # Load and register data only once
        if self._raw_data is not None:
            return self._raw_data

        data = [dict(np.load(p, allow_pickle=False)) for p in self._data_paths]
        for d in data:
            d.update({
                'uid': str(d['uid']),
                'created': int(d['created']),
                'meta': json.loads(str(d['meta'])),
                })
        data = sorted(data, key=lambda d: d['created'])

        # Register runs and compile info
        run_ids = [self.run_info.register(d) for d in data]
        self.run_info.compile()

        # Zip together run IDs and data
        self._raw_data = list(zip(run_ids, data))

        return self._raw_data

    def _prep_data(self, raw_data):

        full_data = []
        dtype = np.float32
        for run_id, d in raw_data:

            # Extract arrays and ensure correct dtype
            targets = torch.tensor(d['targets'].astype(dtype))
            landmarks = torch.tensor(d['landmarks'].astype(dtype))
            blendshapes = torch.tensor(d['blendshapes'].astype(dtype))
            transforms = torch.tensor(d['transforms'].astype(dtype))
            origins = torch.tensor(d['origins'].astype(dtype))
            moving = torch.tensor(d['moving'])
            assert len({x.shape[0] for x in (
                targets, landmarks, blendshapes,
                transforms, origins, moving)}) == 1

            # TODO: Use the `moving` booleans to optionally mask out either
            # moving targets or stationary targets.

            # Register the run
            run_ids = torch.empty(len(targets), dtype=int)
            run_ids[:] = run_id

            # Get corresponding camera ID tensor
            cam_ids = self.run_info.get_camera_ids(run_ids)

            # Convert targets and origins from pixels to centimeters
            meta = d['meta']
            screen = meta['screen']
            # rich.print(screen)
            ppcm = INCH_TO_CM * screen['physicalDotsPerInch']
            targets /= ppcm
            origins /= ppcm

            # Sanity check
            win_w, win_h = screen['physicalSize']  # millimeters
            win_w /= 10
            win_h /= 10
            assert targets.min() >= 0
            assert targets.max(0).values[0] <= win_w
            assert targets.max(0).values[1] <= win_h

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
            bin_ids = self._get_target_bins(targets)

            # Extract blendshapes of interest (related to the eyes)
            blendshapes = extract_blendshapes(blendshapes)

            # Join it all together and flip the first and second dim
            data = (
                targets,
                landmarks,
                blendshapes,
                transforms,
                run_ids,
                cam_ids,
                bin_ids,
                )
            assert len({x.shape[0] for x in data}) == 1
            data = list(zip(*data))

            # Add to full data
            full_data.extend(data)

        return full_data

    def _get_target_bins(self, targets):

        # Use same range for both horizontal and vertical bins
        count = self._target_bin_count
        bounds = torch.linspace(targets.min(), targets.max(), count + 1)

        # Sort targets into horizontal and vertical bins
        bins = torch.bucketize(targets, bounds, right=False)
        bins[bins == 0] = 1  # move points on lower bound into first bin
        bins -= 1
        assert bins.min() == 0 and bins.max() == count - 1

        # Combine x and y bin indices into single index
        bin_ids = bins[:, 1] * count + bins[:, 0]

        return bin_ids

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


def print_camera(model, loader, device):
    for item in loader:
        run_id = torch.tensor([int(item[-3][0])]).to(device)
        cam_id = torch.tensor([int(item[-2][0])]).to(device)
        break
    with torch.no_grad():
        A = model.camera(run_id, cam_id)

    print(f'\nCAMERA {int(cam_id)}:\n')
    print(A[0].cpu().numpy())
    print()


def freeze_params(mod):
    for param in mod.parameters():
        param.requires_grad = False


def unfreeze_params(mod):
    for param in mod.parameters():
        param.requires_grad = True


def train(
        model,
        loader,
        freeze=None,
        unfreeze=None,
        optimizer=None,
        criterion=None,
        loss_ema=None,
        loss_stop=None,
        max_epochs=None,
        noise=None,
        device=None,
        callback=None,
        stop_event=None,
        ):

    # Defaults
    loss_ema = loss_ema or 0.5
    loss_stop = loss_stop or 5
    max_epochs = max_epochs or 200

    # Prepare model
    if device:
        model = model.to(device)
    model.train()

    # Selectively freeze layers
    unfreeze_params(model)
    if freeze is True:
        freeze_params(model)
    elif isinstance(freeze, (list, tuple)):
        for mod in freeze:
            freeze_params(mod)
    if unfreeze is True:
        unfreeze_params(model)
    elif isinstance(unfreeze, (list, tuple)):
        for mod in unfreeze:
            unfreeze_params(mod)
    # for name, param in model.named_parameters():
    #     print(name, param.requires_grad)
    # print(model)

    # Prepare optimizer
    optimizer = optimizer or optim.Adam(model.parameters(), lr=0.001)

    # Prepare criterion
    criterion = criterion or AccLoss()

    # Vars for saving best model versions
    avg_loss = None
    best_loss = None
    best_epoch = None
    best_model = None

    # Iterate epochs
    for epoch in range(max_epochs):

        # Training
        losses = [step.loss for step in generic_epoch(
            model,
            optimizer,
            criterion,
            loader,
            train=True,
            noise=noise,
            device=device,
            )]
        _avg_loss = sum(losses) / len(losses)
        if avg_loss is None:
            avg_loss = _avg_loss
        else:
            # Exponential moving average
            w = loss_ema
            assert 0 < w and w <= 1
            avg_loss = w*_avg_loss + (1-w)*avg_loss

        # Print status
        if callback:
            callback(epoch, max_epochs, loss=avg_loss)
        print(
            f'Epoch [{epoch + 1}/{max_epochs}], '
            f'Loss: {avg_loss:.3f}',
            flush=True)

        # Save model version
        if best_loss is None or best_loss > avg_loss:
            best_loss = avg_loss
            best_epoch = epoch
            best_model = deepcopy(model)

        # Check stopping conditions
        if stop_event and stop_event.is_set():
            break
        elif epoch - best_epoch >= loss_stop:
            break

    print(
        f'Best model at epoch {best_epoch + 1} with loss {best_loss:.3f}',
        flush=True)

    # Unfreeze all layers
    unfreeze_params(best_model)

    return best_model, best_loss


def unpack_camera_result(result):

    landmarks = result.face_landmarks[0]
    landmarks = np.array([[p.x, p.y, p.z] for p in landmarks])

    blendshapes = result.face_blendshapes[0]
    blendshapes = np.array([x.score for x in blendshapes])

    transforms = result.facial_transformation_matrixes[0]

    return landmarks, blendshapes, transforms


class CalibratedModel(EyetekModel):

    @classmethod
    def from_base_model(cls, model_path, device=None):

        # Load base model onto CPU
        base_model = EyetekModel.load(model_path, device=torch.device('cpu'))
        base_kwargs = base_model.model_kwargs

        # Instantiate finetuning model and transfer weights
        model = cls(migrate=False, **base_kwargs)
        model.load_state_dict(base_model.state_dict())
        model.migrate()

        # Optionally send to device
        if device:
            model = model.to(device)

        return model

    def __init__(self, *args, migrate=True, **kwargs):
        super().__init__(*args, **kwargs)
        if migrate:
            self.migrate()

    def migrate(self):

        # Replace the camera module with singleton embedding
        max_runs = 1
        max_cams = 1
        self.camera = VirtualCamera(
            max_runs=max_runs,
            max_cams=max_cams,
            cam_list=None,
            init_zeros=True,
            )
        self.model_kwargs.update({
            'max_runs': max_runs,
            'max_cams': max_cams,
            })

        # Add a final layer to adjust screen coords
        self.final_adjust = nn.Linear(2, 2, bias=True)
        self.final_adjust.bias.data[:] = 0
        w = self.final_adjust.weight.data
        w[:] = torch.eye(2, device=w.device)[:]

    def forward(self, *args, **kwargs):
        output = super().forward(*args, **kwargs)

        # HACK: increase head sensitivity artificially
        head_sens = 1

        # Project gaze of eyes onto screen coords
        pos = output['pos']
        eyes_ori = output['eyes_ori']
        head_ori = output['head_ori']
        eyes = get_screen_intersect(pos, eyes_ori)
        head = get_screen_intersect(head_sens * pos, head_ori)

        # Apply final linear layer
        output['eyes'] = self.final_adjust(eyes)
        output['head'] = head

        return output


class SmoothCoords:

    def __init__(self, smoothing=7):
        self.smoothing = smoothing
        self.history = []

    def __call__(self, coords):
        hist = self.history
        hist.extend([(x, y) for x, y in coords])
        hist = hist[-self.smoothing:]
        loc_x, loc_y = 0, 0
        for _loc in hist:
            loc_x += _loc[0]
            loc_y += _loc[1]
        loc_x /= len(hist)
        loc_y /= len(hist)
        return (loc_x, loc_y)


class InferenceThread(threading.Thread):

    def __init__(self, model_path, get_result):
        super().__init__(daemon=True, name='inference')
        self._model_path = model_path
        self._get_result = get_result
        self._stopping = False

        self._latest_result_time = 0
        self.latest_pred = {}

    def stop(self):
        self._stopping = True

    def run(self):

        # print('Loading', self._model_path)
        device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        model = CalibratedModel.load(self._model_path, device=device)
        model.eval()

        noise_repeat = 3
        noise_scale = 0.3
        noise_inj = NoiseInjector(
            repeat=noise_repeat, scale=noise_scale, inc_orig=True)

        run_ids = torch.tensor([0]).to(device)
        cam_ids = torch.tensor([0]).to(device)

        smoothing = 7
        smooth_eyes = SmoothCoords(smoothing * noise_repeat)
        smooth_head = SmoothCoords(smoothing * noise_repeat)
        smooth_gest = []

        while not self._stopping:

            # Get latest camera data
            data = self._get_result()
            if data is None:

                # Clear positions if now stale
                if time.time() - self._latest_result_time > 5:
                    self.latest_pred = {}

                time.sleep(0.001)  # throttle
                continue
            self._latest_result_time = time.time()

            # Unpack mediapipe inference
            result = data['result']
            try:
                landmarks, blendshapes, transforms = unpack_camera_result(result)  # noqa: E501
            except IndexError:
                continue

            # Extract gesture probabilities
            gestures = {
                name: float(blendshapes[idx]) for idx, name in (
                    # (6, 'cheekPuff'),
                    (9, 'eyeBlinkLeft'),
                    (10, 'eyeBlinkRight'),
                    # (32, 'mouthFunnel'),
                    (38, 'mouthPucker'),
                    (44, 'mouthSmileLeft'),
                    (45, 'mouthSmileRight'),
                    )}

            # Extract eye probabilities
            blendshapes = extract_blendshapes(blendshapes)

            # Convert to pytorch tensors
            # landmarks = torch.tensor(landmarks.astype(np.float32))
            blendshapes = torch.tensor(blendshapes.astype(np.float32))
            transforms = torch.tensor(transforms.astype(np.float32))

            # Add batch dim and send to device
            # landmarks = landmarks[None].to(device)
            blendshapes = blendshapes[None].to(device)
            transforms = transforms[None].to(device)

            # Inject random noise for variance
            model_args = noise_inj(blendshapes, transforms, run_ids, cam_ids)

            # Model inference
            with torch.no_grad():
                output = model(*model_args)

            # Project gaze of eyes onto screen coords
            # pos = output['pos']
            # ori = output['eyes_ori']
            # out = get_screen_intersect(pos, ori)
            eyes = output['eyes'].cpu().numpy()
            head = output['head'].cpu().numpy()

            # Important: flip axes
            eyes = -eyes
            head = -head

            # Apply location smoothing
            eyes = smooth_eyes(eyes)
            head = smooth_head(head)

            # Apply gesture smoothing
            smooth_gest.append(gestures)
            smooth_gest = smooth_gest[-smoothing:]
            gestures = dict(smooth_gest[0])
            for _gest in smooth_gest[1:]:
                for k, v in _gest.items():
                    gestures[k] += v
            for k, v in gestures.items():
                gestures[k] /= smoothing
            # rich.print({k: ('%0.3f' % v) for k, v in gestures.items()})

            # Save predictions
            self.latest_pred.update({
                'eyes': eyes,
                'head': head,
                'gestures': gestures,
                })


def save_recording(file_path, results, meta):

    # Sort results
    results = sorted(results.items(), key=itemgetter(0))

    data = []
    blendshape_names = None
    for t, d in results:
        if ('result' not in d) or ('target' not in d):
            continue

        result = d['result']
        try:
            landmarks, blendshapes, transforms = unpack_camera_result(result)  # noqa: E501
        except IndexError:
            continue

        if blendshape_names is None:
            blendshape_names = tuple(
                x.category_name for x in result.face_blendshapes[0])

        image_dims = d['image_shape'][-2::-1]  # (width, height) pair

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


class Finetuner(threading.Thread):

    def __init__(self, data_path, callback=None):
        super().__init__(daemon=True, name='finetuner')
        self._stop_event = threading.Event()
        self._data_path = data_path
        self._callback = callback
        self._model_name = 'base_1726749332.pt'

    def stop(self):
        self._stop_event.set()

    @property
    def stopping(self):
        return self._stop_event and self._stop_event.is_set()

    def _get_callback(self, offset, max_steps):
        if not self._callback:
            return None

        def callback(step, _, **kwargs):
            return self._callback(step + offset, max_steps, **kwargs)

        return callback

    def run(self):

        camera_lr = 0.1
        camera_epochs = 20  # note: higher value required for multi-monitor
        camera_batch_size = 100

        final_lr = 0.01
        final_epochs = 130
        final_batch_size = 700

        total_epochs = camera_epochs + final_epochs

        db = Database(self._data_path)
        criterion = AccLoss(
            order=2,
            beta_z=0.1,
            beta_runs=0,
            beta_gaze=1,
            )
        device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

        # Load eyetek model
        model_path = get_asset_path(self._model_name)
        model = CalibratedModel.from_base_model(model_path)
        model.to(device)
        model.eval()

        if not self.stopping:
            loader = db.load(camera_batch_size, split=None)

        # Solve camera weights location only
        if not self.stopping:

            optimizer = optim.Adam(model.parameters(), lr=camera_lr)
            callback = self._get_callback(0, total_epochs)
            model, loss = train(
                    model,
                    loader,
                    optimizer=optimizer,
                    criterion=criterion,
                    # noise=noise,
                    device=device,
                    loss_stop=camera_epochs,
                    max_epochs=camera_epochs,
                    callback=callback,
                    stop_event=self._stop_event,
                    freeze=True,
                    unfreeze=[model.camera],
                    )
            # print_camera(model, loader, device)

        if not self.stopping:
            loader = db.load(final_batch_size, split=None)

        # Solve remainder of weights
        if not self.stopping:
            optimizer = optim.Adam(model.parameters(), lr=final_lr)
            callback = self._get_callback(camera_epochs, total_epochs)
            noise = NoiseInjector(
                repeat=5,
                scale=1,
                b_std=0.01,
                t_ang_std=0.01,
                t_shift_std=0.5,
                )
            model, loss = train(
                    model,
                    loader,
                    optimizer=optimizer,
                    criterion=criterion,
                    noise=noise,
                    device=device,
                    loss_stop=final_epochs,
                    max_epochs=final_epochs,
                    callback=callback,
                    stop_event=self._stop_event,
                    freeze=[
                        model.camera,
                        # *list(model.head_proc.proc)[:-1],  # all but last
                        model.head_proc,
                        # model.eye_proc,
                        # model.gaze,
                        ],
                    # unfreeze=None,
                    )

        # Save model
        if not self.stopping:
            loss_str = str(int(100*loss)).zfill(4)
            model_name = f'model_{int(time.time())}_{loss_str}.pt'
            model_path = os.path.join(get_finetune_dir(), model_name)
            model.save(model_path, loss=loss)


# if __name__ == '__main__':
#     # data_path = os.path.join(get_finetune_dir(), 'record_1727378382.npz')
#     data_path = os.path.join(get_finetune_dir(), 'record_1727388228.npz')
#     ft = Finetuner(data_path)
#     ft.start()
#     try:
#         ft.join()
#     except KeyboardInterrupt:
#         ft.stop()
