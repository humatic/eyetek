import numpy as np
import torch

from typing import NamedTuple

from .messages import DwellEvent, RawPosition


DEFAULT_DWELL_TIME = 2.5
DEFAULT_ERR_THRESH = 0.2
DEFAULT_RESET_TIME = 0.3
DEFAULT_E_ALPHA = 1.0
DEFAULT_E_BETA = 0.1


class DwellData(NamedTuple):

    loc: tuple[float, float]
    err: float
    n: int
    act: float
    uid: int | None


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

    def __call__(self, x, t):
        assert self._i <= self._j and self._j < len(self._buf)

        # Time of new event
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
        # x: coordinate
        # y: time in seconds (float)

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


class EWMA:

    """Exponentially weighted moving average."""

    def __init__(self, alpha):
        assert 0 < alpha and alpha < 1
        self.alpha = alpha
        self.value = None

    def report(self, value):
        if self.value is None:
            self.value = value
        else:
            self.value = self.alpha * value + (1 - self.alpha) * self.value
        return self.value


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

        # Exponential factor inversely related to dwell time
        self._e_factor = e_alpha / (self._dwell_time + e_beta)

        # Vars for dwell UID and reset logic
        self._latest_act = (None, 0)  # uid, time

    def reset(self):
        self._median.reset()

    def _handle_act(self, act, t, timestamp_ms):

        uid, t0 = self._latest_act

        if act >= 1:
            if not uid:
                uid = timestamp_ms
            t0 = t

        elif uid and (t - t0) > self._reset_time:
            # If the current location deviates from the latest activation
            # for enough time, clear all data from the buffer that belongs
            # to that activation (to allow for an unbiased new activation)
            self._median.reset_at(t0)
            uid = None

        self._latest_act = (uid, t0)

        return uid

    def __call__(self, coord, timestamp_ms):

        # Current time in seconds
        t = timestamp_ms / 1000

        # Compute median value of dwell window
        loc, err, n = self._median(coord, t)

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
        uid = self._handle_act(act, t, timestamp_ms)

        return DwellData(loc=loc, err=err, n=n, act=act, uid=uid)


class DwellEventProcessor(DwellFilter):

    def __call__(self, coord, timestamp_ms):
        assert isinstance(coord, (tuple, list))
        assert isinstance(timestamp_ms, int)

        # Process dwell events
        dwell = super().__call__(coord, timestamp_ms)
        if dwell.uid:
            return DwellEvent(
                timestamp=timestamp_ms,
                uid=dwell.uid,
                coord=dwell.loc,
                error=dwell.err,
                act=dwell.act,
                n=dwell.n,
                )

        return None


class RawPositionDwellEventProcessor(DwellEventProcessor):

    def __call__(self, raw_pos):
        assert isinstance(raw_pos, RawPosition)

        # Extract and combine unfiltered eye coordinates
        bias = 0.5
        wl, wr = bias, (1-bias)
        xl, yl = raw_pos.eye_l.screen
        xr, yr = raw_pos.eye_r.screen
        x = wl*xl + wr*xr
        y = wl*yl + wr*yr
        coord = (x, y)

        return super().__call__(coord, raw_pos.timestamp)
