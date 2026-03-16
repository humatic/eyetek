import torch

from itertools import product
from torch import nn


def head_normal(transforms):

    # Compute the vector from the head to the camera in relation to canonical
    # face space. This data represents which portion of the head is directly
    # facing the camera. As it happens, this vector can be computed simply by
    # taking the 4th column of the inverse of the transformation matrix.
    Ti = torch.inverse(transforms)
    p = Ti[:, :3, 3]

    return p


def head_unit_normal(transforms):

    # Same as `head_normal` but converts the vector to a unit vector
    p = head_normal(transforms)
    n = torch.linalg.vector_norm(p, dim=1, keepdim=True)
    p = p / (n + 1e-8)

    return p


def poly_exponents(n_feat, max_deg):
    """
    Generate all unique polynomial exponents for the given number of features
    up to a maximum degree.
    """
    def filter_(tup):
        return sum(tup) <= max_deg
    poly_exp = filter(filter_, product(range(max_deg + 1), repeat=n_feat))
    poly_exp = [list(reversed(x)) for x in poly_exp]
    return sorted(poly_exp, key=lambda x: sum(x))


def build_poly_label(poly_exp):
    """
    Build string labels for given combination of exponents.
    """
    label = ''
    for i, e in enumerate(poly_exp):
        if not e:
            continue
        i = i if len(str(i)) == 1 else '{%s}' % i
        e = e if len(str(e)) == 1 else '{%s}' % e
        label += '(x_%s^%s)' % (i, e)
    return label or '1'


class SVDModule(nn.Module):

    def __init__(self, n_modes=None):
        super().__init__()
        self.n_modes = n_modes
        self.register_buffer('S', None)
        self.register_buffer('Vh', None)
        self.register_buffer('Bi', None)

    def get_n_feat_out(self, n_feat):
        n_modes = self.n_modes or n_feat
        return min(n_feat, n_modes)

    def fit(self, A):

        # Compute SVD
        U, S, Vh = torch.linalg.svd(A, full_matrices=False)
        self.S = S
        self.Vh = Vh

        # Inverse of singular values
        Si = torch.zeros_like(S)
        Si[S > 0] = 1 / S[S > 0]

        # Let B=diag(S)@Vh then Bi=V@diag(Si)
        Bi = Vh.T @ torch.diag(Si)
        assert torch.allclose(A @ Bi, U, atol=1e-5)

        # Optional dimensionality reduction
        n_modes = self.n_modes or len(S)
        Bi = Bi[:, :n_modes]

        # Save projection matrix
        self.Bi = Bi

        return self.forward(A)

    def forward(self, A):
        return A @ self.Bi


class StandardScaler(nn.Module):

    def __init__(self, with_mean=True, with_std=True):
        super().__init__()
        self.register_buffer('mean', torch.tensor(0))
        self.register_buffer('std', torch.tensor(1))
        self._with_mean = with_mean
        self._with_std = with_std

    def fit(self, X):
        if self._with_mean:
            self.mean = X.mean(0, keepdim=True)
        if self._with_std:
            self.std = X.std(0, keepdim=True)
            self.std[self.std < 1e-8] = 1.0
        return self.forward(X)

    def forward(self, X):
        return (X - self.mean) / self.std


class FeatureLibrary(nn.Module):

    def __init__(self, max_deg=None):
        super().__init__()
        self.register_buffer('exponents', None)
        self._max_deg = max_deg or 2

    def get_n_feat_out(self, n_feat):
        return len(poly_exponents(n_feat, self._max_deg))

    def get_feat_labels(self):
        exponents = [] if self.exponents is None else self.exponents.cpu().numpy()  # noqa: E501
        return [build_poly_label(exp) for exp in exponents]

    def fit(self, X):
        n_feat = X.shape[1]
        self.exponents = torch.tensor(
            poly_exponents(n_feat, self._max_deg), dtype=torch.int32)
        assert all(len(exp) == n_feat for exp in self.exponents)
        return self.forward(X)

    def forward(self, X):
        n_samp, n_feat = X.shape
        theta = []
        for exp in self.exponents:
            candidate = torch.ones(n_samp, dtype=X.dtype, device=X.device)
            for vec, e in zip(X.T, exp):
                candidate *= torch.pow(vec, e)
            theta.append(candidate)
        theta = torch.stack(theta, 1)
        return theta


class Preprocessor(nn.Module):

    def __init__(
            self,
            svd=True,
            svd_modes=None,
            scale_mean=False,
            scale_std=True,
            lib=True,
            lib_max_deg=None,
            ):
        super().__init__()

        self.svd = SVDModule(n_modes=svd_modes) if svd else None
        self.library = FeatureLibrary(max_deg=lib_max_deg) if lib else None
        self.scaler = None
        if scale_mean or scale_std:
            self.scaler = StandardScaler(
                with_mean=scale_mean, with_std=scale_std)

    def get_n_feat_out(self, n_feat):
        if self.svd:
            n_feat = self.svd.get_n_feat_out(n_feat)
        if self.library:
            n_feat = self.library.get_n_feat_out(n_feat)
        return n_feat

    def get_features(self, blendshapes=None, transforms=None, **kwargs):

        # Concatenate all raw features of interest
        A = torch.concat([blendshapes, head_unit_normal(transforms)], 1)

        return A

    def fit(self, _assert=True, **kwargs):
        A = self.get_features(**kwargs)

        # Compute SVD of raw features
        if self.svd:
            A = self.svd.fit(A)

        # Generate feature library
        if self.library:
            A = self.library.fit(A)

        # Scale features
        if self.scaler:
            A = self.scaler.fit(A)

        # Sanity check
        assert torch.allclose(self(**kwargs), A) if _assert else True

        return A

    def forward(self, **kwargs):
        A = self.get_features(**kwargs)
        A = self.svd(A) if self.svd else A
        A = self.library(A) if self.library else A
        A = self.scaler(A) if self.scaler else A
        return A


class Preprocessor2(Preprocessor):

    """
    Exclude all probabilities except the eye directions.
    """

    def __init__(self, flip_norm=False, inc_norm=True, **kwargs):
        super().__init__(**kwargs)
        self.flip_norm = flip_norm
        self.inc_norm = inc_norm

    def get_features(self, blendshapes=None, transforms=None, **kwargs):

        # 0 eyeBlinkLeft
        # 1 eyeBlinkRight
        # 2 eyeLookDownLeft
        # 3 eyeLookDownRight
        # 4 eyeLookInLeft
        # 5 eyeLookInRight
        # 6 eyeLookOutLeft
        # 7 eyeLookOutRight
        # 8 eyeLookUpLeft
        # 9 eyeLookUpRight
        # 10 eyeSquintLeft
        # 11 eyeSquintRight
        # 12 eyeWideLeft
        # 13 eyeWideRight
        blendshapes = blendshapes[:, 2:10]
        left = blendshapes[:, ::2]
        right = blendshapes[:, 1::2]

        if self.inc_norm:
            head1 = head_unit_normal(transforms)
            head2 = head1.clone()
            if self.flip_norm:
                # Flip norm across x-axis to keep in relation to second eye
                head2[:, 0] = -head2[:, 0]
            left = torch.concat([left, head1], 1)
            right = torch.concat([right, head2], 1)

        # Concat left and right eyes by similar columns
        A = torch.concat([left, right], 0)

        return A

    def _reset_batch_dim(self, A):
        n = A.shape[0] // 2
        return torch.concat([A[:n], A[n:]], 1)

    def get_n_feat_out(self):
        feat_out = 7 if self.inc_norm else 4
        return 2 * super().get_n_feat_out(feat_out)

    def fit(self, _assert=True, **kwargs):

        A = super().fit(_assert=False, **kwargs)
        A = self._reset_batch_dim(A)

        # Sanity check
        assert torch.allclose(self(**kwargs), A) if _assert else True

        return A

    def forward(self, **kwargs):
        A = super().forward(**kwargs)
        A = self._reset_batch_dim(A)
        return A
