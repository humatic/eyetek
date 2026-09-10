import logging
import numpy as np
import rich  # noqa: F401
# import time
import torch
# import typing

from collections import deque
from dataclasses import dataclass
from scipy.special import softmax

from eyetek.common import ZmqProcMethod

from .addresses import get_event_sink_addr
from .dwell import DwellFilter
from .event_proxy import (
    RAW_POSITION_EVENT,
    RAW_GESTURE_EVENT,
    POSITION_EVENT,
    subscribe_events,
    unpack_event_message,
    )
from .gestures import GestureProcessor
from .landmarker import LandmarkDataServer
from .messages import (
    # FilteredGesture,
    FilteredPosition,
    LandmarkResultHeader,
    RawGesture,
    RawPosition,
    RawPositionPart,
    )
from .model import load_model, extract_blendshapes

logger = logging.getLogger(__name__)


def _validate_weights(weights):
    if not (isinstance(weights, (list, tuple)) and len(weights) == 3):
        raise ValueError('Weights must be a 3-tuple')
    if any(w < 0 for w in weights):
        raise ValueError('Weight values must be zero or greater')
    w_sum = sum(weights)
    if w_sum == 0:
        raise ValueError('Weights cannot sum to zero')
    weights = tuple(w / w_sum for w in weights)
    return weights


class EWMA:

    """Exponentially weighted moving average."""

    def __init__(self, alpha):
        if not (0 < alpha < 1):
            raise ValueError('alpha must be between 0 and 1')
        self.alpha = alpha
        self.value = None

    def __call__(self, value):
        if self.value is None:
            self.value = value
        else:
            self.value = self.alpha * value + (1 - self.alpha) * self.value
        return self.value


@dataclass
class FilterWindowItem:
    timestamp: int
    combined: tuple[float]
    average: tuple[float] = None


class RawPositionFilter:

    """
    Smooth coordinates and estimate residual variance from stream of
    coordinate data coming from single camera.
    """

    def __init__(
            self,
            src_bias=None,
            alpha=0.3,
            win_len=15,
            ts_cutoff=1000,
            resid_alpha=0.3,
            ):
        if alpha <= 0:
            raise ValueError('alpha must be strictly positive')
        self._alpha = alpha  # higher alpha results in more smoothing
        self._window = deque(maxlen=win_len)
        self._ts_cutoff = ts_cutoff  # milliseconds
        self._resid_ewma = EWMA(resid_alpha)

        # Weights for left eye, right eye, and head
        src_bias = src_bias or (3, 3, 4)
        self._src_bias = _validate_weights(src_bias)

    def _combine_sources(self, raw_pos):
        xl, yl = raw_pos.eye_l.screen
        xr, yr = raw_pos.eye_r.screen
        xh, yh = raw_pos.head.screen
        wl, wr, wh = self._src_bias
        x = wl*xl + wr*xr + wh*xh
        y = wl*yl + wr*yr + wh*yh
        return x, y

    def __call__(self, raw_pos: RawPosition):

        # Combine coords from eyes and head
        timestamp = raw_pos.timestamp
        combined = self._combine_sources(raw_pos)

        # Append latest data to rolling window
        win_item = FilterWindowItem(timestamp, combined)
        self._window.append(win_item)

        # Filter out stale samples from window
        min_ts = timestamp - self._ts_cutoff
        window = [x for x in self._window if min_ts <= x.timestamp]

        # Split window into numpy arrays
        ts_arr = np.array([x.timestamp for x in window], dtype=float)
        coord_arr = np.array([x.combined for x in window], dtype=float)

        # Obtain coefficients for weighted mean by taking softmax of all
        # negative time deltas (relative to most recent time). Weights add
        # up to one and more recent coordinates will have higher weights.
        # Use in-place operations where possible.
        ts_arr -= ts_arr.max()
        ts_arr /= self._alpha
        w = softmax(ts_arr)

        # Compute weighted mean
        average = w @ coord_arr
        win_item.average = average
        avg_arr = np.array([x.average for x in window], dtype=float)

        # Compute and smooth residual variance
        resid = np.mean((coord_arr - avg_arr)**2, axis=0)
        resid = self._resid_ewma(resid)

        return average, resid


def fuse_coords(
    ts_arr: np.ndarray,
    coord: np.ndarray,
    resid: np.ndarray,
    recency_tau_ms: float = 250.0,
    min_variance: float = 1e-6,
):
    """
    Fuse already-smoothed coordinate estimates from multiple streams.

    Parameters
    ----------
    ts_arr : (N,)
        Age of each sample relative to the most recent sample, in ms.
        0 = most recent.

    coord : (N, 2)
        Smoothed [x, y] coordinate for each stream/sample.

    resid : (N, 2)
        Residual variance [var_x, var_y] for each coordinate.

    recency_tau_ms : float
        Time constant for exponential recency weighting.
        Weight contribution falls as exp(-age / tau).

    min_variance : float
        Lower bound on variance to prevent a near-zero variance
        from completely dominating the fusion.

    Returns
    -------
    fused : (2,)
        Fused [x, y] coordinate.

    fused_var : (2,)
        Estimated variance of the fused x/y coordinates.

    weights : (N, 2)
        Final normalized weight assigned to each input for x/y.
    """

    ts_arr = np.asarray(ts_arr, dtype=float)
    coord = np.asarray(coord, dtype=float)
    resid = np.asarray(resid, dtype=float)

    if ts_arr.ndim != 1:
        raise ValueError("ts_arr must be 1D")

    if coord.shape != (len(ts_arr), 2):
        raise ValueError("coord must have shape (N, 2)")

    if resid.shape != (len(ts_arr), 2):
        raise ValueError("resid must have shape (N, 2)")

    # Age-based recency weight
    ts_arr = ts_arr - ts_arr.max()
    recency = np.exp(ts_arr / recency_tau_ms)

    # Precision = inverse variance.
    variance = np.maximum(resid, min_variance)
    precision = 1.0 / variance

    # Combined weight: precision × recency.
    weights = precision * recency[:, None]

    # Ignore invalid rows.
    # valid = (
    #     np.isfinite(ts_arr)
    #     & np.isfinite(coord).all(axis=1)
    #     & np.isfinite(resid).all(axis=1)
    #     & (resid >= 0).all(axis=1)
    # )
    # weights[~valid] = 0.0

    weight_sum = weights.sum(axis=0)
    assert len(weight_sum) == 2

    if np.any(weight_sum <= 0):
        raise ValueError("No valid samples available for fusion")

    # Normalize weights independently for x/y.
    weights /= weight_sum

    # Weighted coordinate.
    fused = np.sum(weights * coord, axis=0)

    # Variance of precision-weighted independent measurements.
    fused_var = 1.0 / weight_sum

    return fused, fused_var, weights


class RawPositionAggregator:

    def __init__(
            self,
            raw_pos_kwargs=None,
            dwell_kwargs=None,
            fuse_kwargs=None,
            ):
        self._raw_pos_kwargs = raw_pos_kwargs or {}
        self._fuse_kwargs = fuse_kwargs or {}
        self._filters = {}  # camera uid -> pos and dwell filters
        self._latest = {}  # camera uid -> most recent results

        # Dwell filter to be applied to fused coordinates
        self._filter_dwell = None
        if dwell_kwargs is not False:
            self._filter_dwell = DwellFilter(**(dwell_kwargs or {}))

    def __call__(self, raw_pos):
        return self.proc_raw_pos(raw_pos)

    def _init_filter(self):
        return RawPositionFilter(**self._raw_pos_kwargs)

    def _get_filter(self, camera):
        assert isinstance(camera, str)
        f = self._filters.get(camera, None)
        if f is None:
            f = self._init_filter()
            self._filters[camera] = f
        return f

    def fuse_coords(self, ts_arr, coord_arr, resid_arr):
        if len(ts_arr) >= 2:
            fused, _, _ = fuse_coords(
                ts_arr,
                coord_arr,
                resid_arr,
                **self._fuse_kwargs,
                )
        else:
            fused = coord_arr.squeeze(0)

        assert fused.shape[:] == (2,)

        return fused

    def proc_raw_pos(self, raw_pos):

        # Compute and track filtered coord per-camera
        camera = raw_pos.camera
        filter_pos = self._get_filter(camera)
        coord, resid = filter_pos(raw_pos)
        self._latest[camera] = (raw_pos.timestamp, coord, resid)

        # Gather latest coords from all sources into numpy arrays
        ts_arr, coord_arr, resid_arr = zip(*self._latest.values())
        ts_arr = np.array(ts_arr, dtype=float)
        coord_arr = np.array(coord_arr, dtype=float)
        resid_arr = np.array(resid_arr, dtype=float)

        # Fuse coordinates from all cameras over time
        fused = self.fuse_coords(ts_arr, coord_arr, resid_arr).tolist()
        timestamp_ms = int(ts_arr.max())

        dwell_uid = 0
        dwell_act = 0
        if self._filter_dwell:
            dwell = self._filter_dwell(fused, timestamp_ms)
            dwell_uid = dwell.uid or 0
            dwell_act = dwell.act

        return FilteredPosition(
            timestamp=timestamp_ms,
            coord=fused,
            dwell_uid=dwell_uid,
            dwell_act=dwell_act,
            )


class FilterWorker(ZmqProcMethod):

    def __init__(self, *args, raw_pos_agg=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._raw_pos_agg = raw_pos_agg or RawPositionAggregator()

    def run(self, zmq_mgr):

        inference_in = subscribe_events(
            zmq_mgr, raw_position=True, raw_gesture=True)

        sink_addr = get_event_sink_addr()
        inference_out = zmq_mgr.connect('PUB', sink_addr)

        with self.new_exit_stack():

            while self.keep_running():

                if inference_in.poll(200):
                    msg_type, msg = inference_in.recv_multipart()
                    msg = unpack_event_message(msg_type, msg)

                    if msg_type == RAW_POSITION_EVENT:
                        # rich.print('RAW_POSITION_EVENT', msg)
                        out_msg = self._raw_pos_agg(msg)
                        inference_out.send_multipart(
                            [POSITION_EVENT, out_msg.pack()])

                    elif msg_type == RAW_GESTURE_EVENT:
                        # rich.print('RAW_GESTURE_EVENT', msg)
                        pass  # TODO


class InferenceProcessor:

    def __init__(self, model_path):
        self._model_path = model_path
        self._model = None  # lazy load
        self._device = None

    def initialize(self):
        self._model = self.load_model()
        self._device = next(self._model.parameters()).device
        self._gest_proc = GestureProcessor()

    def load_model(self):
        """Load model into memory (defaults to GPU if available)."""
        return load_model(path=self._model_path)

    def get_camera_run_id(self, header):
        return 0  # TODO

    def proc_face_results(self, socket, result_arr):
        """
        """

        # Build batched model input from face results
        landmarks, blendshapes, transforms, run_ids = [], [], [], []
        for header, result in result_arr:
            _landmarks, _blendshapes, _transforms = result
            landmarks.append(_landmarks)
            blendshapes.append(_blendshapes)
            transforms.append(_transforms)
            run_ids.append(self.get_camera_run_id(header))
        landmarks = np.stack(landmarks, 0)
        blendshapes = np.stack(blendshapes, 0)
        transforms = np.stack(transforms, 0)

        # Extract blendshapes of interest (related to the eyes)
        blendshapes = extract_blendshapes(blendshapes)

        # Convert to pytorch tensors
        landmarks = torch.tensor(landmarks)
        blendshapes = torch.tensor(blendshapes)
        transforms = torch.tensor(transforms)
        run_ids = torch.tensor(run_ids, dtype=torch.int32)
        assert landmarks.ndim == 3 and landmarks.dtype == torch.float32
        assert blendshapes.ndim == 2 and blendshapes.dtype == torch.float32
        assert transforms.ndim == 3 and transforms.dtype == torch.float32
        assert run_ids.ndim == 1 and run_ids.dtype == torch.int32

        # Send tensors to device
        landmarks = landmarks.to(self._device)
        blendshapes = blendshapes.to(self._device)
        transforms = transforms.to(self._device)
        run_ids = run_ids.to(self._device)

        # TODO: Without the correct run ids corresponding to our cameras,
        # the output will be all messed up. For now just use the default_run_id
        run_ids = None

        # Model inference
        with torch.no_grad():
            output = self._model(
                landmarks=landmarks,
                blendshapes=blendshapes,
                transforms=transforms,
                run_ids=run_ids,
                )

        # Return to CPU if needed
        assert isinstance(output, dict)
        for k, v in list(output.items()):
            assert isinstance(v, torch.Tensor)
            output[k] = v.cpu()

        # Send raw position message over socket for each result
        screen = output['screen'].tolist()
        eyes_pos = output['eyes_pos'].tolist()
        eyes_ori = output['eyes_ori'].tolist()
        head_pos = output['head_pos'].tolist()
        head_ori = output['head_ori'].tolist()
        canon_eyes_ori = output['canon_eyes_ori'].tolist()
        canon_head_ori = output['canon_head_ori'].tolist()
        for i in range(len(screen)):
            _screen = screen[i]                  # [3, 2]
            _eyes_pos = eyes_pos[i]              # [2, 3]
            _eyes_ori = eyes_ori[i]              # [2, 3]
            _head_pos = head_pos[i]              # [3]
            _head_ori = head_ori[i]              # [3]
            _canon_eyes_ori = canon_eyes_ori[i]  # [2, 3]
            _canon_head_ori = canon_head_ori[i]  # [3]
            msg = RawPosition(
                header.camera,
                header.timestamp,
                RawPositionPart(  # left eye
                    screen=_screen[0],
                    pos=_eyes_pos[0],
                    ori=_eyes_ori[0],
                    rel_ori=_canon_eyes_ori[0],
                    ),
                RawPositionPart(  # right eye
                    screen=_screen[1],
                    pos=_eyes_pos[1],
                    ori=_eyes_ori[1],
                    rel_ori=_canon_eyes_ori[1],
                    ),
                RawPositionPart(  # head
                    screen=_screen[2],
                    pos=_head_pos,
                    ori=_head_ori,
                    rel_ori=_canon_head_ori,
                    ),
                )
            socket.send_multipart([RAW_POSITION_EVENT, msg.pack()])

        # Compute facial gestures
        for header, result in result_arr:
            _, _blendshapes, _transforms = result
            # TODO: Instead of performing full gesture determination right
            # here and now, simply extract any relevant signals into a
            # compressed format to be fully processed downstream. This will
            # enable possible fusion from multiple cameras, similar to how
            # position inferencing works.
            gestures = self._gest_proc(
                face_blendshapes=_blendshapes,
                face_transforms=_transforms,
                timestamp=header.timestamp,
                )
            for sig in gestures:
                self._send_gesture(socket, header, sig)

    def proc_pose_results(self, socket, result_arr):
        """
        """

        # Compute pose gestures
        for header, result in result_arr:
            timestamp = header.timestamp
            landmarks, _ = result
            # TODO: Instead of performing full gesture determination right
            # here and now, simply extract any relevant signals into a
            # compressed format to be fully processed downstream. This will
            # enable possible fusion from multiple cameras, similar to how
            # position inferencing works.
            gestures = self._gest_proc(
                pose_landmarks=landmarks,
                timestamp=timestamp,
                )
            for sig in gestures:
                self._send_gesture(socket, header, sig)

    def _send_gesture(self, socket, header, sig):
        # Convert to bytes and send over socket
        msg = RawGesture(
            camera=header.camera,
            timestamp=header.timestamp,
            uid=sig.id,
            type=sig.type.value,
            )
        socket.send_multipart([RAW_GESTURE_EVENT, msg.pack()])

    def __call__(self, socket, result_arr):
        """
        Process the given face/pose results and send all final inference
        messages over the given socket.
        """
        if not self._model:
            raise RuntimeError('Model not loaded')
        assert isinstance(result_arr, (list, tuple))

        # Extract and process face results
        face_results = [x for x in result_arr if x[0].is_face_result]
        if face_results:
            self.proc_face_results(socket, face_results)

        # Extract and process pose results
        pose_results = [x for x in result_arr if x[0].is_pose_result]
        if pose_results:
            self.proc_pose_results(socket, pose_results)


class InferenceWorker(ZmqProcMethod):

    """
    Reads incoming landmark data and infers raw position and gesture signals.
    The input is batched before passing to the positioning model.
    See FilterWorker for post-processing and merging logic.
    """

    def __init__(
            self,
            *args,
            model_path=None,
            processor=None,
            filter_kwargs=None,
            **kwargs
            ):
        super().__init__(*args, **kwargs)

        if not model_path:
            raise ValueError('Model path required')
        model_path = model_path

        self._processor = processor or InferenceProcessor(model_path)

        self._enable_filter = filter_kwargs is not False
        self._filter_kwargs = filter_kwargs or dict()

    def run(self, zmq_mgr):

        event_socket = subscribe_events(
            zmq_mgr, face_result=True, pose_result=True)

        sink_addr = get_event_sink_addr()
        inference_socket = zmq_mgr.connect('PUB', sink_addr)

        with self.new_exit_stack():

            landmark_server = self.enter_context(LandmarkDataServer())

            if self._enable_filter:
                self.start_thread(FilterWorker, **self._filter_kwargs)

            # Load pytorch model
            self._processor.initialize()

            while self.keep_running():

                if event_socket.poll(200):

                    # Receive and unpack all available landmark messages
                    result_arr = []
                    for msg_type, msg in zmq_mgr.recv_all(event_socket, max_count=50):  # noqa: E501
                        header = LandmarkResultHeader.unpack(msg)
                        result = landmark_server.get_result(header, copy=True)
                        if result:
                            result_arr.append((header, result))

                    # Process all results as a single batch
                    self._processor(inference_socket, result_arr)


def _test():

    import time

    agg = RawPositionAggregator()

    for i in range(3):

        for cam in ('1234', '3456', '3456e'):

            msg = RawPosition(
                cam,
                int(time.time()*1000 + i),
                RawPositionPart(  # left eye
                    screen=(6+i, 5+i),
                    pos=(1, 2, 3),
                    ori=(2, 3, 4),
                    rel_ori=(3, 4, 5),
                    ),
                RawPositionPart(  # right eye
                    screen=(6+i, 5-2*i),
                    pos=(1, 2, 3),
                    ori=(2, 3, 4),
                    rel_ori=(3, 4, 5),
                    ),
                RawPositionPart(  # head
                    screen=(6, 5),
                    pos=(1, 2, 3),
                    ori=(2, 3, 4),
                    rel_ori=(3, 4, 5),
                    ),
                )

            msg2 = agg(msg)
            rich.print(msg2)


if __name__ == '__main__':
    _test()
