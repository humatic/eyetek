import numpy as np
import torch.nn as nn


class BetterSoftPlus(nn.Softplus):

    def __init__(self, yint=0.5, beta=1.0, threshold=20.0):
        super().__init__(beta=beta, threshold=threshold)
        self.scale = float(np.log(2) / beta / yint)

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
