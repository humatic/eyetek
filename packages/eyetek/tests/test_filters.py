import numpy as np
import pytest

from eyetek import inference as inference_module
from eyetek.event_proxy import unpack_event_message
from eyetek.gestures import Gesture, GestureState
from eyetek.inference import (
    _tracked_inputs,
    AdaptiveXYFilter,
    ComponentMixer,
    FilterWorker,
    FuseCoordinateStreams,
    RawPositionAggregator,
    ResidualVarianceEstimator,
    _sort_holding,
)
from eyetek.messages import (
    FilteredPosition,
    LandmarkResultHeader,
    RawGesture,
    RawPosition,
    RawPositionPart,
)
from eyetek.utils import EWMA


def test_ewma():
    with pytest.raises(ValueError):
        EWMA(1.0)
    f = EWMA(0.25)
    assert f(4.0) == 4.0  # first value passes through
    assert f(8.0) == pytest.approx(0.25 * 8 + 0.75 * 4)


def test_adaptive_filter_suppresses_jitter_and_passes_jumps():
    f = AdaptiveXYFilter(threshold=2.0)
    np.testing.assert_array_equal(f((0.0, 0.0)), (0.0, 0.0))
    small = f((0.1, 0.0))
    assert 0 < small[0] < 0.01  # jitter barely moves the output
    np.testing.assert_array_equal(f((5.0, 5.0)), (5.0, 5.0))


def test_residual_variance_is_zero_for_constant_input():
    est = ResidualVarianceEstimator()
    for _ in range(10):
        var = est((1.0, 2.0))
    np.testing.assert_allclose(var, 0.0)


def test_fuse_single_constant_stream():
    fuse = FuseCoordinateStreams()
    for t in range(0, 300, 33):
        coord, var = fuse("cam", t, (3.0, -1.0))
    np.testing.assert_allclose(coord, (3.0, -1.0))
    assert np.all(var > 0)


def test_fuse_prefers_the_steadier_stream():
    fuse = FuseCoordinateStreams()
    rng = np.random.default_rng(0)
    for t in range(0, 2000, 33):
        fuse("steady", t, (0.0, 0.0))
        noisy = rng.normal(10.0, 3.0, size=2)
        coord, _ = fuse("noisy", t + 1, tuple(noisy))
    assert np.all(np.abs(coord) < 1.0)


def test_mixer_weights_select_components():
    pos = np.array([[1.0, 1.0], [3.0, 3.0], [10.0, -10.0]])
    var = np.ones((3, 2))
    head_only = ComponentMixer(weights=[0, 0, 1], adaptive_thresh=False)
    xy, _ = head_only(pos, var)
    np.testing.assert_allclose(xy, (10.0, -10.0))
    eyes_only = ComponentMixer(weights=[1, 1, 0], adaptive_thresh=False)
    xy, _ = eyes_only(pos, var)
    np.testing.assert_allclose(xy, (2.0, 2.0))


def test_mixer_weights_by_precision():
    pos = np.array([[0.0, 0.0], [10.0, 10.0], [0.0, 0.0]])
    var = np.array([[1e-4, 1e-4], [1.0, 1.0], [1.0, 1.0]])
    mixer = ComponentMixer(weights=[1, 1, 0], adaptive_thresh=False)
    xy, mixed_var = mixer(pos, var)
    assert np.all(xy < 0.01)
    assert np.all(mixed_var < 1e-3)


def _raw_position(timestamp, xy):
    part = RawPositionPart(
        screen=xy, pos=(0, 0, 50), ori=(0, 0, 1), rel_ori=(0, 0, 1)
    )
    return RawPosition("ab" * 8, timestamp, part, part, part)


def test_raw_position_aggregator():
    agg = RawPositionAggregator(mixer_kwargs=dict(adaptive_thresh=False))
    for t in range(1000, 1300, 33):
        out = agg(_raw_position(t, (4.0, 5.0)))
    assert isinstance(out, FilteredPosition)
    assert out.timestamp == t  # source timestamp is preserved
    np.testing.assert_allclose(out.mixed_pos, (4.0, 5.0))
    np.testing.assert_allclose(out.eye_l_pos, (4.0, 5.0))


class _Socket:
    """Collects the messages sent to it."""

    def __init__(self):
        self.sent = []

    def send_multipart(self, frames):
        self.sent.append(unpack_event_message(*frames))


def test_filter_worker_ends_gestures_whose_signals_stop(monkeypatch):
    clock = {"now": 0}
    monkeypatch.setattr(inference_module, "get_now_ms", lambda: clock["now"])
    worker = FilterWorker()
    socket = _Socket()

    # Signals arrive 300 ms after their frames
    for t in range(10_000, 10_500, 33):
        clock["now"] = t + 300
        smile = RawGesture("ab" * 8, t, Gesture.SMILE.value, 1.0, 0.0)
        worker._handle_raw_gest(smile, socket)
        worker._handle_idle_gest(socket)
    assert [GestureState(m.state) for m in socket.sent] == [
        GestureState.ACTIVE
    ]

    # Without more, the gesture ends 0.4 s after the last one arrived (not
    # after its frame)
    clock["now"] = t + 401
    worker._handle_idle_gest(socket)
    assert len(socket.sent) == 1
    clock["now"] = t + 300 + 401
    worker._handle_idle_gest(socket)
    assert [GestureState(m.state) for m in socket.sent] == [
        GestureState.ACTIVE,
        GestureState.INACTIVE,
    ]
    assert socket.sent[-1].timestamp == clock["now"]


def _header(timestamp):
    return LandmarkResultHeader("ab" * 8, timestamp, "shm", 0, 0, 1)


def test_sort_holding():
    outputs = [_raw_position(t, (0, 0)) for t in (10, 20, 30)]
    ready, holding = _sort_holding([], outputs)
    assert ready == outputs and holding == []

    # Inputs from t=20 are still pending: later outputs must wait
    ready, holding = _sort_holding([(_header(20), None)], outputs)
    assert [m.timestamp for m in ready] == [10, 20]
    assert [m.timestamp for m in holding] == [30]


def test_inference_leaves_out_untracked_cameras():
    class Header:
        def __init__(self, camera):
            self.camera = camera

    inputs = [(Header("a"), 1), (Header("b"), 2)]
    assert _tracked_inputs(inputs, None) == inputs
    assert _tracked_inputs(inputs, {"a"}) == [inputs[0]]
