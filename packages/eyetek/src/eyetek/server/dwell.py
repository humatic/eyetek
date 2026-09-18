import numpy as np
import rich  # noqa: F401
import torch

from collections import deque
from dataclasses import dataclass
from typing import NamedTuple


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
        # Note: 64-bit is very important for float timestamps
        self._buf = np.zeros((buf_size, 1+size), dtype=np.float64)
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
        self._latest_act = (None, 0)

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

    def __call__(self, coord, timestamp_ms, scale=1):
        assert isinstance(coord, (tuple, list, np.ndarray))
        assert isinstance(timestamp_ms, int)

        # Current time in seconds
        t = timestamp_ms / 1000

        # Scale input coord to make dwell consistent across setups
        coord = np.asarray(coord) / scale

        # Compute median value of dwell window
        loc, err, n = self._median(coord, t)

        # Undo temporary scaling
        loc = loc * scale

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


@dataclass
class DwellStability:
    """
    Estimate how stationary a 2D coordinate stream is.

    Parameters
    ----------
    dwell_dur : float
        Lookback duration, in seconds, used for displacement and velocity.

    velocity_scale : float
        Velocity at which velocity stability falls substantially.
        Same spatial units / second as the input coordinates.

    displacement_scale : float
        Displacement at which displacement stability falls substantially.
        Same spatial units as the input coordinates.

    filter_window : int
        Number of recent samples used by the L1 temporal filter.
    """

    dwell_dur: float
    velocity_scale: float
    displacement_scale: float
    filter_window: int = 5

    def __post_init__(self):
        if self.dwell_dur <= 0:
            raise ValueError("dwell_dur must be > 0")

        if self.velocity_scale <= 0:
            raise ValueError("velocity_scale must be > 0")

        if self.displacement_scale <= 0:
            raise ValueError("displacement_scale must be > 0")

        if self.filter_window < 1:
            raise ValueError("filter_window must be >= 1")

        # (timestamp, filtered_xy)
        self._history = deque()

        # Raw samples used by the L1 filter.
        self._filter_history = deque(maxlen=self.filter_window)

    def update(self, t, xy):
        """
        Add a coordinate sample and return stability in [0, 1].

        Parameters
        ----------
        t : float
            Timestamp in seconds.

        xy : array-like, shape (2,)
            Current x-y coordinate.

        Returns
        -------
        stability : float
            0 = unstable / moving
            1 = highly stable / stationary
        """
        xy = np.asarray(xy, dtype=float)

        if xy.shape != (2,):
            raise ValueError("xy must have shape (2,)")

        # L1 / median temporal filter.
        # Median is an L1-optimal estimator, so this gives us a
        # robust local coordinate estimate without needing the
        # previous rolling spatial median.
        self._filter_history.append(xy)

        filtered_xy = np.median(
            np.asarray(self._filter_history),
            axis=0,
        )

        # Store filtered coordinate
        self._history.append((float(t), filtered_xy))

        # Keep only enough history to calculate dwell displacement.
        cutoff = t - self.dwell_dur

        while len(self._history) > 1 and self._history[1][0] <= cutoff:
            self._history.popleft()

        # We don't have enough history yet.
        if len(self._history) < 2:
            return 0.0

        _, xy_first = self._history[0]
        t_prev, xy_prev = self._history[-2]
        t_new, xy_new = self._history[-1]

        # Velocity
        dt = t_new - t_prev
        if dt <= 0:
            return 0.0
        velocity = np.linalg.norm(xy_new - xy_prev) / dt

        # Displacement
        displacement = np.linalg.norm(xy_new - xy_first)

        # Convert measurements into stability scores
        displacement_stability = np.exp(
            -(displacement / self.displacement_scale) ** 2
        )

        velocity_stability = np.exp(
            -(velocity / self.velocity_scale) ** 2
        )

        # Combine. Geometric mean means both measurements need to be good.
        stability = np.sqrt(
            displacement_stability * velocity_stability
        )

        return float(np.clip(stability, 0.0, 1.0))


class DwellFuser:

    """
    EXPERIMENTAL

    Merge dwell state from multiple streams into one DwellData.

    Parameters
    ----------
    dwells : sequence[DwellData]
        One dwell record per stream.

    fused_coord : (2,) array-like
        Coordinate produced by the position fusion stage.

    resid_arr : (N, 2) array-like
        Per-stream x/y residual variances from position fusion.

    state : DwellFusionState
        Persistent state across calls.

    dt_ms : float
        Time since previous fusion step.

    activation_threshold : float
        Aggregate activation required to start a dwell.

    release_threshold : float
        Aggregate activation below which an active dwell begins
        its release timer.

    release_ms : float
        How long activation must remain below release_threshold
        before ending the dwell.

    err_scale : float
        Scale factor controlling how strongly DwellData.err
        affects confidence.

    Returns
    -------
    merged : DwellData
        Merged dwell event.

    state : DwellFusionState
        Updated state.
    """

    def __init__(
        self,
        activation_threshold=0.75,
        release_threshold=0.35,
        release_ms=150.0,
        err_scale=10.0,
        recency_tau_ms=250,
    ):
        self._activation_threshold = activation_threshold
        self._release_threshold = release_threshold
        self._release_ms = release_ms
        self._err_scale = err_scale
        self._recency_tau_ms = recency_tau_ms

        # Vars for dwell UID and reset logic
        self._latest_act = (None, 0)  # uid, time

    def _handle_act(self, act, timestamp_ms):

        uid, t0 = self._latest_act
        active = bool(uid)

        if not active:

            if act >= self._activation_threshold:
                # New dwell event
                uid = timestamp_ms
                t0 = timestamp_ms

        else:
            # Existing dwell
            if act < self._release_threshold:
                if (timestamp_ms - t0) >= self._release_ms:
                    uid = None
            else:
                # Still active
                t0 = timestamp_ms

        self._latest_act = (uid, t0)

        return uid

    def __call__(self, dwells, ts_arr, resid_arr=None):

        if len(dwells) < 2:
            raise ValueError('2 or more DwellData required')

        acts = np.asarray([d.act for d in dwells], dtype=float)
        errs = np.asarray([d.err for d in dwells], dtype=float)

        # Dwell err is L1 spatial error. Smaller is better.
        #
        # exp(-err / scale) gives:
        #   err = 0       -> 1.0
        #   err = scale   -> ~0.37
        #
        err_conf = np.exp(-np.maximum(errs, 0.0) / self._err_scale)

        # TODO: maybe don't use "errs" because it is already used to manufacture "acts"

        # Time recency
        timestamp_ms = ts_arr.max()
        ts_arr = ts_arr - timestamp_ms
        recency = np.exp(ts_arr / self._recency_tau_ms)

        # Combine error and recency to get confidence measure
        conf_arr = err_conf * recency

        # Augment confidence with residual variance of positions if available
        if resid_arr is not None:

            # Position uncertainty. Use mean x/y variance as a simple scalar.
            assert resid_arr.shape[:] == (len(dwells), 2)
            pos_var = np.mean(np.maximum(resid_arr, 1e-9), axis=1)

            # Higher uncertainty -> lower confidence.
            pos_conf = 1.0 / (1.0 + pos_var)

            # Combined confidence.
            conf_arr = conf_arr * pos_conf

        # Ignore invalid streams.
        # valid = (
        #     np.isfinite(acts)
        #     & np.isfinite(errs)
        #     & np.isfinite(confidence)
        # )
        # conf_arr[~valid] = 0.0
        # acts = np.clip(acts, 0.0, 1.0)

        weight_sum = conf_arr.sum()

        if weight_sum > 0:
            weights = conf_arr / weight_sum
        else:
            weights = np.zeros(len(dwells))

        # Merge activation
        merged_act = float(np.sum(weights * acts))
        uid = self._handle_act(merged_act, timestamp_ms)

        return uid, merged_act
