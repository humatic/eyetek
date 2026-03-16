import numpy as np
import rich  # noqa: F401
import time
import torch
import uuid
# import torch.nn.functional as F

from collections import namedtuple
from ..utils import EWA


# class RollingMedian2:

#     def __init__(self, size, limit=2.0):
#         self.limit = limit

#         # Rolling buffer of shape [N, (t, x1, x2, ...)]
#         self._buf = torch.zeros(0, 1+size, dtype=torch.float32)

#     def __call__(self, x):

#         # Time of new event
#         t = time.perf_counter()
#         t_min = t - self.limit

#         # Form tensor from incoming event
#         row = torch.tensor([t, *x])

#         # Grow the buffer until events begin to expire
#         expired = self._buf[:, 0] < t_min
#         arg = torch.argwhere(expired)
#         if len(arg):
#             # Overwrite expired index with new row
#             i = arg[0]
#             self._buf[i] = row
#             expired[i] = False
#         else:
#             # There are no expired indices, so grow buffer
#             self._buf = torch.cat([self._buf, row.unsqueeze(0)], 0)
#             expired = F.pad(expired, (0, 1), value=False)

#         # Extract values within window time length
#         window = self._buf[~expired, 1:]
#         n = len(window)

#         # Find median values and mean L1 error
#         med = torch.median(window, 0).values
#         err = (window - med).abs().mean()

#         return med, err, n


# class RollingMedian3:

#     def __init__(self, size, limit=2.0):
#         self.limit = limit

#         # Rolling buffer of shape [N, (t, x1, x2, ...)]
#         self._buf = torch.zeros(0, 1+size, dtype=torch.float32)

#     def __call__(self, x):

#         # Time of new event
#         t = time.perf_counter()
#         t_min = t - self.limit

#         # Exclude stale entries
#         buf = self._buf
#         for i, row in enumerate(buf):
#             if t_min <= row[0]:
#                 # Row timestamp is within window
#                 buf = buf[i:]
#                 break

#         # Insert new row from incoming event
#         row = torch.tensor([t, *x])
#         self._buf = torch.cat([buf, row.unsqueeze(0)], 0)

#         # Find median values and mean L1 error
#         n = len(self._buf)
#         med = torch.median(self._buf, 0).values
#         err = (self._buf - med).abs().mean()

#         return med, err, n


class RollingMedianAlt:

    def __init__(self, size, limit=2.0, buf_len=1000):
        self.limit = limit

        # Rolling buffer of shape [N, (t, x1, x2, ...)]
        self._buf = torch.zeros(buf_len, 1+size, dtype=torch.float32)
        self._i = 0
        self._j = 0

    def rotate_buffer(self):
        buf = torch.zeros_like(self._buf)
        n = self._j - self._i
        assert n >= 0
        if n >= len(buf):
            raise RuntimeError('Buffer exceeded; try increasing its length')
        buf[:n] = self._buf[self._i:self._j]
        self._buf = buf
        self._i = 0
        self._j = n

    def __call__(self, x):
        assert self._i <= self._j and self._j < len(self._buf)

        # Time of new event
        t = time.perf_counter()
        t_min = t - self.limit

        # Remove stale entries
        i = self._i
        while i < self._j and self._buf[i, 0] < t_min:
            i += 1
        self._i = i
        # for i in range(self._i, self._j):
        #     if self._buf[i, 0] < t_min:
        #         self._i = i+1

        # Insert new row from incoming event
        self._buf[self._j] = torch.tensor([t, *x])
        self._j += 1

        # Rotate buffer if it has run out of space
        if self._j >= len(self._buf):
            self.rotate_buffer()

        # Extract values within window time length
        window = self._buf[self._i:self._j, 1:]
        n = len(window)

        # Find median values and mean L1 error
        med = torch.median(window, 0).values
        err = (window - med).abs().mean()

        return med, err, n


class RollingMedian:

    """
    This version is considerably simpler than RollingMedianAlt, but it is just
    slightly slower. An acceptable tradeoff.
    """

    def __init__(self, size, limit=2.0, buf_size=None):
        self.limit = limit

        # Rolling buffer of shape [N, (t, x1, x2, ...)]
        buf_size = int(limit * 100) if buf_size is None else buf_size
        self._buf = np.zeros((buf_size, 1+size), dtype=np.float32)
        self._i = 0

    def reset(self):
        self._buf[:, 0] = 0

    def reset_at(self, t):
        """
        Reset buffer up to given time (inclusive).
        """
        mask = self._buf[:, 0] <= t
        self._buf[mask, 0] = 0

    def __call__(self, x, t):

        # Validate numpy or torch array input
        if isinstance(x, (np.ndarray, torch.Tensor)):
            if x.ndim == 2:
                assert x.shape[0] == 1
                x = x[0]
            assert x.ndim == 1
        assert len(x) == self._buf.shape[1] - 1

        # Insert tensor from incoming event
        self._buf[self._i] = [t, *x]
        self._i = (self._i + 1) % len(self._buf)

        # Extract values within window time length
        t_min = t - self.limit
        mask = self._buf[:, 0] >= t_min
        window = self._buf[mask, 1:]
        n = len(window)

        # Find median values and mean L1 error
        med = np.median(window, 0)
        err = float(np.abs(window - med).mean())

        return med, err, n


DwellData = namedtuple('DwellData', ['loc', 'err', 'n', 'act', 'uid'])


DEFAULT_DWELL_TIME = 2.5
DEFAULT_ERR_THRESH = 0.2
DEFAULT_RESET_TIME = 0.3
DEFAULT_E_ALPHA = 1.0
DEFAULT_E_BETA = 0.1


class DwellFilter:

    def __init__(
            self,
            dwell_time=DEFAULT_DWELL_TIME,
            err_thresh=DEFAULT_ERR_THRESH,
            reset_time=DEFAULT_RESET_TIME,
            e_alpha=DEFAULT_E_ALPHA,
            e_beta=DEFAULT_E_BETA,
            ):
        self._dwell_time = dwell_time
        self._err_thresh = err_thresh
        # self._lower_err = lower_err
        # self._upper_err = upper_err
        self._reset_time = reset_time
        self._median = RollingMedian(2, limit=dwell_time)

        self._min_fps = 15  # minimum expected events per second

        # For tracking typical time delta between events
        self._prev_t = time.perf_counter()
        self._dt_ewa = EWA(0.2)
        self._dt_ewa_warmup = 0

        # Exponential factor inversely related to dwell time
        self._e_factor = e_alpha / (self._dwell_time + e_beta)

        # Vars for dwell UID and reset logic
        self._latest_act = (None, 0)  # uid, time

    def reset(self):
        self._median.reset()

    def _get_avg_dt(self, t):
        dt = t - self._prev_t
        self._prev_t = t
        # A warmup period forces the avg dt very small for initial iterations
        self._dt_ewa_warmup += 1
        warmup = min(1, self._dt_ewa_warmup / 20)
        return self._dt_ewa.report(dt) * warmup

    def _handle_act(self, act):

        uid, t0 = self._latest_act

        if act >= 1:
            if not uid:
                # Create new 8-char hex UID for the activation
                uid = uuid.uuid4().hex[:8]
            t0 = time.perf_counter()

        elif uid and (time.perf_counter() - t0) > self._reset_time:
            # If the current location deviates from the latest activation
            # for enough time, clear all data from the buffer that belongs
            # to that activation (to allow for an unbiased new activation)
            self._median.reset_at(t0)
            uid = None

        self._latest_act = (uid, t0)

        return uid

    def __call__(self, x):

        # Current time
        t = time.perf_counter()

        # Track average time delta
        # avg_dt = self._get_avg_dt(t)
        # assert avg_dt >= 0

        # Compute median value of dwell window
        loc, err, n = self._median(x, t)

        # Expected number of events within dwell window
        # exp_n = self._dwell_time / avg_dt
        exp_n = self._min_fps * self._dwell_time

        # Number of events as ratio of window max (with 10% buffer)
        full = max(0., min(1., n / (0.9 * exp_n)))

        # Infer a scalar corresponding to "how close" dwell activation is.
        # A value of one or greater is an activation.
        act = np.exp(self._e_factor * (self._err_thresh - err))

        # Limit the activation until the window is sufficiently filled
        act = float(min(act, full))

        # Get activation UID and check for dwell reset
        uid = self._handle_act(act)

        return DwellData(loc=loc, err=err, n=n, act=act, uid=uid)


def main_test():

    T = torch.linspace(0, 10, 1000)
    dt = float(T[1] - T[0])
    X = 0.1*T**2 - T
    X += torch.cos(7*T)
    X += 0.5*torch.sin(50*T)
    X = 2 + X / (1 + 0.01*torch.exp(T))
    X += 0.02*torch.randn_like(X)  # noise

    # Random outliers
    _ratio = 0.1
    I = torch.randperm(len(T))[:int(len(T)*_ratio)]
    X[I] += 0.8 * torch.randn_like(I, dtype=X.dtype)

    X = torch.stack([X, X+1], 1)

    f = DwellFilter()

    perf = 0
    perf_i = 0

    for i, t, x in zip(range(len(T)), T, X):
        time.sleep(dt)

        _t1 = time.perf_counter()
        dwell = f(x)
        _t2 = time.perf_counter()

        print(dwell)

        perf += _t2 - _t1
        perf_i += 1

    print(perf / perf_i)


if __name__ == '__main__':
    main_test()
