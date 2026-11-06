import logging
import numpy as np
import rich  # noqa: F401
import torch

from collections import deque
from operator import itemgetter

from .utils import EWMA


logger = logging.getLogger(__name__)


DEFAULT_DWELL_TIME = 2.5  # seconds
DEFAULT_ACT_THRESH = 0.5  # in range [0, 1]
DEFAULT_WINDOW_DUR = 0.5  # seconds
DEFAULT_VEL_SCALE_0 = 2.5  # cm/time (instant)
DEFAULT_VEL_SCALE_1 = 1.8  # cm/time (full window)
DEFAULT_EWMA_ALPHA = 0.6  # in range [0, 1]


DWELL_PRESETS_DEFAULT_INDEX = 2
DWELL_PRESETS = [
    dict(
        label="Very Lenient",
        dwell_kwargs=dict(
            dwell_time=round(0.8 * DEFAULT_DWELL_TIME, ndigits=2),
            act_thresh=round(0.8 * DEFAULT_ACT_THRESH, ndigits=2),
            vel_scale_0=round(3.0 * DEFAULT_VEL_SCALE_0, ndigits=2),
            vel_scale_1=round(2.5 * DEFAULT_VEL_SCALE_1, ndigits=2),
            ewma_alpha=round(0.7 * DEFAULT_EWMA_ALPHA, ndigits=2),
            window_dur=DEFAULT_WINDOW_DUR,
        ),
    ),
    dict(
        label="Lenient",
        dwell_kwargs=dict(
            dwell_time=DEFAULT_DWELL_TIME,
            act_thresh=round(0.9 * DEFAULT_ACT_THRESH, ndigits=2),
            vel_scale_0=round(2.0 * DEFAULT_VEL_SCALE_0, ndigits=2),
            vel_scale_1=round(1.5 * DEFAULT_VEL_SCALE_1, ndigits=2),
            ewma_alpha=round(0.9 * DEFAULT_EWMA_ALPHA, ndigits=2),
            window_dur=DEFAULT_WINDOW_DUR,
        ),
    ),
    dict(
        label="Default",
        dwell_kwargs=dict(
            dwell_time=DEFAULT_DWELL_TIME,
            act_thresh=DEFAULT_ACT_THRESH,
            vel_scale_0=DEFAULT_VEL_SCALE_0,
            vel_scale_1=DEFAULT_VEL_SCALE_1,
            ewma_alpha=DEFAULT_EWMA_ALPHA,
            window_dur=DEFAULT_WINDOW_DUR,
        ),
    ),
    dict(
        label="Strict",
        dwell_kwargs=dict(
            dwell_time=round(1.5 * DEFAULT_DWELL_TIME, ndigits=2),
            act_thresh=DEFAULT_ACT_THRESH,
            vel_scale_0=round(0.9 * DEFAULT_VEL_SCALE_0, ndigits=2),
            vel_scale_1=round(0.9 * DEFAULT_VEL_SCALE_1, ndigits=2),
            ewma_alpha=DEFAULT_EWMA_ALPHA,
            window_dur=DEFAULT_WINDOW_DUR,
        ),
    ),
    dict(
        label="Very Strict",
        dwell_kwargs=dict(
            dwell_time=round(1.8 * DEFAULT_DWELL_TIME, ndigits=2),
            act_thresh=DEFAULT_ACT_THRESH,
            vel_scale_0=round(0.8 * DEFAULT_VEL_SCALE_0, ndigits=2),
            vel_scale_1=round(0.8 * DEFAULT_VEL_SCALE_1, ndigits=2),
            ewma_alpha=DEFAULT_EWMA_ALPHA,
            window_dur=DEFAULT_WINDOW_DUR,
        ),
    ),
]


class RollingMedianAlt:
    def __init__(self, size, limit=2.0, buf_len=1000):
        self.limit = limit

        # Rolling buffer of shape [N, (t, x1, x2, ...)]
        self._buf = torch.zeros(buf_len, 1 + size, dtype=torch.float32)
        self._i = 0
        self._j = 0

    def rotate_buffer(self):
        buf = torch.zeros_like(self._buf)
        n = self._j - self._i
        assert n >= 0
        if n >= len(buf):
            raise RuntimeError("Buffer exceeded; try increasing its length")
        buf[:n] = self._buf[self._i : self._j]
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
        window = self._buf[self._i : self._j, 1:]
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
        self._buf = np.zeros((buf_size, 1 + size), dtype=np.float64)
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
    """
    Estimate how stationary a 2D coordinate stream is.

    Parameters
    ----------
    duration : float
        Lookback duration, in seconds, used for displacement and velocity.

    velocity_scale : float
        Velocity at which velocity stability falls substantially.
        Same spatial units / second as the input coordinates.
    """

    def __init__(
        self,
        window_dur=DEFAULT_WINDOW_DUR,
        vel_scale_0=DEFAULT_VEL_SCALE_0,  # pixels/time
        vel_scale_1=DEFAULT_VEL_SCALE_1,  # pixels/time
        ewma_alpha=DEFAULT_EWMA_ALPHA,
        history_len=None,
    ):

        if window_dur <= 0:
            raise ValueError("window_dur must be > 0")
        self._window_dur = window_dur

        if vel_scale_0 <= 0:
            raise ValueError("vel_scale_0 must be > 0")
        self._vel_scale_0 = vel_scale_0

        if vel_scale_1 <= 0:
            raise ValueError("vel_scale_1 must be > 0")
        self._vel_scale_1 = vel_scale_1

        ewma_alpha = max(min(ewma_alpha, 1), 0)
        self._ewma = EWMA(ewma_alpha)
        maxlen = int(window_dur * 50) if history_len is None else history_len
        self._history = deque(maxlen=maxlen)

    def __call__(self, *args, **kwargs):
        return self.update(*args, **kwargs)

    def __len__(self):
        return len(self._history)

    def _append_sorted(self, t, xy):
        q = self._history
        q.append((t, xy))
        # Compare last two items and resort if needed.
        # This should hopefully happen infrequently.
        if len(q) >= 2 and q[-2][0] > t:
            logger.debug("Resorting history deque")
            arr = sorted(q, key=itemgetter(0))
            self._history.clear()
            self._history.extend(arr)

    def get_last_td(self):
        if len(self._history) < 2:
            raise RuntimeError("Not enough samples")
        return self._history[-1][0] - self._history[-2][0]

    def update(self, t, xy):

        # Validate input
        t = float(t)
        xy = np.asarray(xy, dtype=float)
        if xy.shape != (2,):
            raise ValueError("xy must have shape (2,)")

        # Apply smoothing to coordinates
        xy = self._ewma(xy)

        # Append to history deque (maintain sorted state)
        self._append_sorted(t, xy)
        # Discard stale history
        cutoff = self._history[-1][0] - self._window_dur
        while self._history[0][0] < cutoff:
            self._history.popleft()

        # We don't have enough history yet
        if len(self._history) < 2:
            return 0.0

        # Get first, last, and second to last items
        t_first, xy_first = self._history[0]
        t_prev, xy_prev = self._history[-2]
        t_new, xy_new = self._history[-1]

        # Instant velocity
        dt = t_new - t_prev
        assert dt >= 0
        vel_0 = np.linalg.norm(xy_new - xy_prev) / (dt + 1e-8)

        # Velocity as measured from beginning of window
        dt = t_new - t_first
        assert dt >= 0
        vel_1 = np.linalg.norm(xy_new - xy_first) / (dt + 1e-8)

        # Convert measurements into stability scores
        stability_0 = np.exp(-((vel_0 / self._vel_scale_0) ** 2))
        stability_1 = np.exp(-((vel_1 / self._vel_scale_1) ** 2))

        # Combine. Geometric mean means both measurements need to be good.
        stability = np.sqrt(stability_0 * stability_1)

        # print('vel_0=%.3f vel_1=%.3f stab_0=%.3f stab_1=%.3f stab=%.3f' % (
        #     vel_0, vel_1, stability_0, stability_1, stability))

        return float(np.clip(stability, 0.0, 1.0))


class DwellAccumulator:
    def __init__(
        self,
        dwell_time=DEFAULT_DWELL_TIME,
        act_thresh=DEFAULT_ACT_THRESH,
        **dwell_kwargs,
    ):
        self._dwell_time = dwell_time
        self._act_thresh = act_thresh
        self._filter = DwellFilter(**dwell_kwargs)
        self._value = 0

    @property
    def value(self):
        return float(self._value)

    def __call__(self, t, xy):

        stability = self._filter(t, xy)

        if len(self._filter) >= 2:
            dt = self._filter.get_last_td()
            assert dt >= 0
        else:
            dt = 0

        inc = dt / self._dwell_time

        if stability >= self._act_thresh:
            self._value = min(1, self._value + inc)
        else:
            self._value = max(0, self._value - inc)

        return float(self._value)

    def reset(self):
        self._value = 0


class CameraDwell:
    """
    Dwell measured on each camera's own positions, reported as the lowest
    camera's: every camera must be dwelling. With several cameras, their
    fused position can't measure it: before calibration each camera's
    estimate sits somewhere else, so the fused position jumps between them
    and never holds still. Each camera's raw positions go through a filter
    of its own (`make_filter()`, a callable taking a RawPosition and
    returning a FilteredPosition, as the pipeline filters a single
    camera's), whose mixed position is measured. With one camera, this is
    the dwell of the pipeline's own position.

    The `cameras` (UIDs) are expected: one that hasn't sent a position yet,
    or none for `stale_after` seconds while another has, isn't dwelling
    (it doesn't see the face).
    """

    def __init__(self, make_filter, cameras=(), stale_after=1.0,
                 **dwell_kwargs):  # fmt: skip
        self._make_filter = make_filter
        self._dwell_kwargs = dwell_kwargs
        self._expected = list(cameras)
        self._stale_after = stale_after
        self._cameras = {}  # camera UID -> (filter, accumulator)
        self._last_seen = {}  # camera UID -> its newest timestamp (s)

    def _camera(self, camera_uid):
        camera = self._cameras.get(camera_uid)
        if camera is None:
            camera = (
                self._make_filter(),
                DwellAccumulator(**self._dwell_kwargs),
            )
            self._cameras[camera_uid] = camera
        return camera

    def dwelling(self, camera_uid):
        """A camera's dwell, 0..1 (0 if it doesn't see the face)."""
        if not self._seen_recently(camera_uid):
            return 0.0
        return self._cameras[camera_uid][1].value

    def _seen_recently(self, camera_uid):
        seen = self._last_seen.get(camera_uid)
        if seen is None:
            return False
        return max(self._last_seen.values()) - seen <= self._stale_after

    def _uids(self):
        uids = list(self._expected)
        uids += [uid for uid in self._cameras if uid not in uids]
        return uids

    @property
    def value(self):
        """The lowest camera's dwell, 0..1."""
        return min((self.dwelling(uid) for uid in self._uids()), default=0.0)

    def add(self, raw_pos, measure=True):
        """
        Take in a camera's raw position. The position filters see every
        one; the dwell is measured only if `measure` (e.g. not while the
        eyes move to a new target). Returns the dwell, or None if not
        measuring.
        """
        position_filter, accumulator = self._camera(raw_pos.camera)
        position = position_filter(raw_pos)
        self._last_seen[raw_pos.camera] = max(
            raw_pos.timestamp / 1000,
            self._last_seen.get(raw_pos.camera, float("-inf")),
        )
        if not measure:
            return None
        accumulator(position.timestamp / 1000, position.mixed_pos)
        return self.value

    def reset(self):
        """Every camera's dwell starts over (a new target)."""
        for _, accumulator in self._cameras.values():
            accumulator.reset()


def _test():
    t_arr = np.linspace(10, 20, 100)
    xy_arr = np.random.rand(len(t_arr), 2)
    f = DwellFilter()
    for t, xy in zip(t_arr, xy_arr):
        s = f(t, xy)
        print(f"{s:.4f}")


if __name__ == "__main__":
    _test()
