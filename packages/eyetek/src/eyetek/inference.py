import dataclasses
import logging
import numpy as np
import os
import rich

# import time
import torch
# import typing

from collections import deque

from eyetek.common import ZmqProcMethod, get_now_ms

from .addresses import get_event_sink_addr
from .assets import get_base_model_path
from .assist import AssistFilter
from .error_maps import camera_errors
from .body import (
    STALE_AFTER,
    BodyJoystick,
    face_lean_features,
    lean_features,
)
from .event_proxy import (
    send_event,
    subscribe_events,
    unpack_event_message,
)
from .gestures import GestureProcessor, RawGestureAggregator
from .landmarker import LandmarkDataServer
from .messages import (
    # FilteredGesture,
    FilteredPosition,
    Joystick,
    JoystickType,
    LandmarkResultHeader,
    RawGesture,
    RawLean,
    RawPosition,
    RawPositionPart,
)
from .model import load_model, extract_blendshapes
from .utils import EWMA


logger = logging.getLogger(__name__)


def _validate_weights(weights):
    if not (isinstance(weights, (list, tuple)) and len(weights) == 3):
        raise ValueError("Weights must be a 3-tuple")
    if any(w < 0 for w in weights):
        raise ValueError("Weight values must be zero or greater")
    w_sum = sum(weights)
    if w_sum == 0:
        raise ValueError("Weights cannot sum to zero")
    weights = tuple(w / w_sum for w in weights)
    return weights


class ResidualVarianceEstimator:
    def __init__(self, alpha=0.4, beta=0.1):
        self._est_ma = EWMA(alpha)
        self._var_ma = EWMA(beta)

    def __call__(self, xy):
        xy = np.asarray(xy, dtype=float)

        # Grab the current estimate (prior to updating with new coord).
        # This gives us a "one step ahead" prediction error. Otherwise,
        # the estimate includes the latest coord and the residual will be
        # smaller than it otherwise would be.
        estimate = self._est_ma.value
        if estimate is None:
            estimate = xy
        self._est_ma.update(xy)

        # Residual error
        residual = xy - estimate

        # Track average residual variance
        variance = self._var_ma(residual**2)

        return variance


class FuseCoordinateStreams:
    """
    Fuse raw position data coming in from different camera streams.
    Intended be used individually for each of the different body components
    present on all streams (i.e. left/right eyes and head).
    """

    def __init__(
        self,
        win_len=24,
        ts_grace_ms=50,
        ts_tau_ms=100,
        min_variance=1e-6,
        resvar_kwargs=None,
        error=None,
    ):
        self._window = deque(maxlen=win_len)
        self._ts_grace_ms = ts_grace_ms
        self._ts_tau_ms = ts_tau_ms
        self._min_variance = min_variance
        self._resvar_kwargs = resvar_kwargs or {}
        self._resid_estim = {}
        # Each stream's calibration error in cm at a position, error(stream
        # ID, xy), or None (see error_maps): it adds to the stream's
        # variance, looked up where the streams were last fused
        self._error = error
        self._fused = None

    def _get_estimator(self, stream_id):
        assert isinstance(stream_id, str)
        est = self._resid_estim.get(stream_id, None)
        if est is None:
            est = ResidualVarianceEstimator(**self._resvar_kwargs)
            self._resid_estim[stream_id] = est
        return est

    def __call__(self, stream_id, timestamp_ms, coord):

        # Track new coordinate along with estimate of residual variance,
        # and the stream's calibration error where the streams are looking
        estimator = self._get_estimator(stream_id)
        variance = estimator(coord)
        error_var = 0.0
        if self._error is not None:
            at = coord if self._fused is None else self._fused
            # The error is a distance: half its square on each axis
            error_var = self._error(stream_id, at) ** 2 / 2
        self._window.append((timestamp_ms, coord, variance, error_var))

        # Split into numpy arrays
        ts_arr, xy_arr, var_arr, err_arr = zip(*self._window)
        ts_arr = np.array(ts_arr)
        xy_arr = np.array(xy_arr, dtype=float)
        var_arr = np.array(var_arr, dtype=float)
        err_arr = np.array(err_arr, dtype=float)[:, None]

        # Precision as inverse variance
        var_arr = np.maximum(var_arr, self._min_variance)
        precision = 1.0 / var_arr

        # Obtain coefficients for weighted mean by taking softmax of all
        # negative time deltas (relative to most recent timestamp plus a
        # grace period). Weights add up to one and more recent coordinates
        # will have higher weights.
        ts_arr = np.minimum(0, ts_arr - ts_arr.max() + self._ts_grace_ms)
        recency = np.exp(ts_arr / self._ts_tau_ms)

        # Multiply precision and recency to create combined weights
        weights = precision * recency[:, None]
        weight_sum = weights.sum(axis=0)
        assert len(weight_sum) == 2 and not np.any(weight_sum <= 0)

        # Variance of precision-weighted independent measurements
        fused_var = 1.0 / weight_sum

        # The coordinate weighs the streams' calibration errors too. They
        # only choose between streams: the variance passed on stays the
        # jitter's, so that mixing the parts (eyes, head) is unchanged.
        if self._error is not None:
            weights = recency[:, None] / (var_arr + err_arr)
            weight_sum = weights.sum(axis=0)

        # Normalize weights independently for x/y
        weights /= weight_sum

        # Weighted coordinate
        fused_coord = np.sum(weights * xy_arr, axis=0)

        self._fused = fused_coord
        return fused_coord, fused_var


class AdaptiveXYFilter:
    """
    Spatially adaptive filter. It's a nonlinear adaptive exponential
    filter that uses the distance between the incoming point and the
    current filtered point to decide how much of the new point to accept.

    Small jittery movements should be suppressed, while allowing larger
    movements to pass through unchanged.
    """

    def __init__(self, threshold):
        """
        threshold : float
            Spatial scale at which filtering becomes inactive.
        """
        self.threshold = float(threshold)
        self._y = None

    def __call__(self, xy):
        return self.update(xy)

    def update(self, xy):
        """Process one streaming (x, y) coordinate."""
        point = np.asarray(xy, dtype=float)

        # Initialize without filtering the first sample.
        if self._y is None:
            self._y = point
            return self._y.copy()

        delta = point - self._y
        dist2 = np.dot(delta, delta)
        t2 = self.threshold**2

        # Normalized distance squared.
        r2 = min(dist2 / t2, 1.0)

        # Smoothstep: 0 -> no update, 1 -> full update.
        alpha = r2 * (3.0 - 2.0 * r2)

        self._y += alpha * delta

        # Above the threshold, explicitly pass through.
        if dist2 >= t2:
            self._y = point

        return self._y.copy()


def _normalize_weights(w_arr):
    w_arr = np.asarray(w_arr, dtype=float)
    sum_ = w_arr.sum()
    assert sum_ > 0
    w_arr /= sum_
    return w_arr


class ComponentMixer:
    """
    Mix together the three already-fused coordinates from eyes and head into
    a single "mixed" coordinate. Optionally perform additional filtering.
    """

    def __init__(
        self,
        weights=None,
        adaptive_thresh=None,
    ):

        # Mixture weights
        weights = [1, 1, 1] if weights is None else weights
        self._weights = _normalize_weights(weights)
        logger.debug("ComponentMixer weights: %s", self._weights)

        # Final optional filter applied to mixture
        xy_filter = None
        if adaptive_thresh is None:
            adaptive_thresh = 2.5  # default value
        if adaptive_thresh:
            logger.debug("AdaptiveXYFilter threshold: %s", adaptive_thresh)
            xy_filter = AdaptiveXYFilter(adaptive_thresh)
        self._xy_filter = xy_filter

    def __call__(self, *args):
        return self.mix_components(*args)

    def mix_components(self, pos_arr, var_arr):

        assert pos_arr.shape[:] == (3, 2)
        assert var_arr.shape[:] == (3, 2)

        # Create combination of weights
        precision = 1 / np.maximum(var_arr, 1e-6)
        weights = precision * self._weights[:, None]
        weight_sum = weights.sum(axis=0)
        assert len(weight_sum) == 2 and not np.any(weight_sum <= 0)
        weights /= weight_sum

        # Get final coord value and variance
        xy = (weights * pos_arr).sum(axis=0)
        var = 1.0 / weight_sum

        # Reduce small-scale jitter
        if self._xy_filter:
            xy = self._xy_filter(xy)

        return xy, var


class RawPositionAggregator:
    """
    Fuses the cameras' raw positions, each part (eyes, head) on its own,
    then mixes the parts. With `error_maps` ({camera UID: error map}, see
    error_maps), each camera's estimates are weighted by its calibration's
    error where it's looking.
    """

    def __init__(self, fuse_kwargs=None, mixer_kwargs=None, error_maps=None):
        fuse_kwargs = fuse_kwargs or {}
        errors = camera_errors(error_maps)

        def fuser(part):
            error = None
            if errors is not None:

                def error(camera_uid, xy):
                    return errors(camera_uid, part, xy)

            return FuseCoordinateStreams(error=error, **fuse_kwargs)

        self._eye_l_fuser = fuser("eye_l")
        self._eye_r_fuser = fuser("eye_r")
        self._head_fuser = fuser("head")
        self._mixer = ComponentMixer(**(mixer_kwargs or {}))

    def __call__(self, raw_pos):
        return self.proc_raw_pos(raw_pos)

    def proc_raw_pos(self, raw_pos):

        # Left eye screen position
        eye_l_pos, eye_l_var = self._eye_l_fuser(
            raw_pos.camera, raw_pos.timestamp, raw_pos.eye_l.screen
        )

        # Right eye screen position
        eye_r_pos, eye_r_var = self._eye_r_fuser(
            raw_pos.camera, raw_pos.timestamp, raw_pos.eye_r.screen
        )

        # Head screen position
        head_pos, head_var = self._head_fuser(
            raw_pos.camera, raw_pos.timestamp, raw_pos.head.screen
        )

        # Concat all 3 components into single numpy arrays
        pos_arr = np.array([eye_l_pos, eye_r_pos, head_pos], dtype=float)
        var_arr = np.array([eye_l_var, eye_r_var, head_var], dtype=float)

        # Final mixed position
        mixed_pos, mixed_var = self._mixer(pos_arr, var_arr)

        # It's important to pass the original timestamp coming from the
        # source camera because it is needed for accurate alignment in later
        # steps, such as calibration. In the case of a multi-camera setup,
        # the inferencing code elsewhere works hard to realign any timesteps
        # that arrive from cameras/landmarkers out of step. In other words,
        # these FilteredPosition messages should *generally* be sent out in
        # order, but it isn't 100% guaranteed.
        timestamp = raw_pos.timestamp

        return FilteredPosition(
            timestamp=timestamp,
            eye_l_pos=eye_l_pos,
            eye_l_var=eye_l_var,
            eye_r_pos=eye_r_pos,
            eye_r_var=eye_r_var,
            head_pos=head_pos,
            head_var=head_var,
            mixed_pos=mixed_pos,
            mixed_var=mixed_var,
        )


class JoystickAggregator:
    """The body joystick, from the cameras' lean features (see body.py)."""

    def __init__(self, **joystick_kwargs):
        self._joystick = BodyJoystick(**joystick_kwargs)
        self._last = None  # latest Joystick message

    def __call__(self, raw_lean):
        return self.proc_raw_lean(raw_lean)

    def proc_raw_lean(self, raw_lean):
        """The Joystick message for a RawLean, if it's valid."""
        state = self._joystick.update(
            raw_lean.camera,
            raw_lean.timestamp,
            (raw_lean.right, raw_lean.forward),
        )
        if state is None:
            return []
        self._last = Joystick(
            timestamp=raw_lean.timestamp,
            type=JoystickType.BODY,
            angle=tuple(state.lean),
            velocity=tuple(state.velocity),
            active=state.active,
        )
        return [self._last]

    def idle(self, now):
        """
        A Joystick message at rest if it was moving but has had no frames
        for a while (e.g. no body in view), once; else None.
        """
        last = self._last
        if last is None or not last.active:
            return None
        if now - last.timestamp <= STALE_AFTER * 1000:
            return None
        return self.stop(now)

    def stop(self, now):
        """
        A Joystick message at rest if it's moving (e.g. tracking stops),
        once; else None.
        """
        last = self._last
        if last is None or not last.active:
            return None
        zero = (0.0, 0.0)
        self._last = Joystick(now, last.type, zero, zero, False)
        return self._last


class AssistAggregator:
    """
    Body assist: leaning offsets the positions from the head and eyes (see
    assist.py). Its positions keep the face's components and variance.
    """

    def __init__(self, **assist_kwargs):
        self._filter = AssistFilter(**assist_kwargs)

    def proc_position(self, filtered_pos):
        """The assisted FilteredPosition for one from the face."""
        xy = self._filter.position(
            filtered_pos.timestamp, filtered_pos.mixed_pos
        )
        return dataclasses.replace(filtered_pos, mixed_pos=tuple(xy))

    def proc_joystick(self, joystick):
        """Update the offset; the next position has it."""
        self._filter.joystick(joystick.timestamp, joystick.velocity)


# How calibration mixes a camera's positions: the eyes only, without the
# jitter filter (dwell is measured on, and calibrations trained from, where
# the eyes look)
CALIBRATION_WEIGHTS = (1, 1, 0)


def calibration_position_filter():
    """A camera's position filter as the calibration pipeline runs it."""
    return RawPositionAggregator(
        mixer_kwargs=dict(
            weights=list(CALIBRATION_WEIGHTS), adaptive_thresh=False
        )
    )


class FilterWorker(ZmqProcMethod):
    def __init__(
        self,
        *args,
        fuse_kwargs=None,
        mixer_kwargs=None,
        error_maps=None,
        joystick_kwargs=None,
        assist_kwargs=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._raw_pos_agg = RawPositionAggregator(
            fuse_kwargs=fuse_kwargs,
            mixer_kwargs=mixer_kwargs,
            error_maps=error_maps,
        )
        self._raw_gest_agg = RawGestureAggregator()

        # The body joystick, if used
        self._joystick_agg = None
        if joystick_kwargs is not None:
            self._joystick_agg = JoystickAggregator(**joystick_kwargs)

        # Body assist: leaning offsets the positions, if on
        self._assist_agg = None
        if assist_kwargs is not None:
            self._assist_agg = AssistAggregator(**assist_kwargs)

    def _handle_raw_pos(self, raw_pos, out_socket):
        out_msg = self._raw_pos_agg(raw_pos)
        if self._assist_agg:
            out_msg = self._assist_agg.proc_position(out_msg)
        send_event(out_socket, out_msg)

    def _handle_raw_lean(self, raw_lean, out_socket):
        if self._joystick_agg:
            for out_msg in self._joystick_agg(raw_lean):
                self._send_joystick(out_msg, out_socket)

    def _send_joystick(self, joystick, out_socket):
        send_event(out_socket, joystick)
        if self._assist_agg:
            self._assist_agg.proc_joystick(joystick)

    def _handle_raw_gest(self, raw_gest, out_socket):
        out_msg = self._raw_gest_agg(raw_gest, get_now_ms())
        if out_msg:
            send_event(out_socket, out_msg)

    def _handle_idle_gest(self, out_socket):
        for out_msg in self._raw_gest_agg.idle(get_now_ms()):
            send_event(out_socket, out_msg)

    def run(self, zmq_mgr):

        inference_in = subscribe_events(
            zmq_mgr,
            raw_position=True,
            raw_gesture=True,
            raw_lean=self._joystick_agg is not None,
        )

        # It lingers on closing, to send the last messages (the gestures
        # ended and the joystick at rest on stopping) rather than drop them
        sink_addr = get_event_sink_addr()
        inference_out = zmq_mgr.connect("PUB", sink_addr, linger=1000)

        with self.new_exit_stack():
            try:
                while self.keep_running():
                    if inference_in.poll(200):
                        msg_type, msg = inference_in.recv_multipart()
                        msg = unpack_event_message(msg_type, msg)

                        if isinstance(msg, RawPosition):
                            self._handle_raw_pos(msg, inference_out)

                        elif isinstance(msg, RawGesture):
                            self._handle_raw_gest(msg, inference_out)

                        elif isinstance(msg, RawLean):
                            self._handle_raw_lean(msg, inference_out)

                    if self._joystick_agg:
                        idle = self._joystick_agg.idle(get_now_ms())
                        if idle:
                            self._send_joystick(idle, inference_out)

                    # Gestures end when their signals stop (no face in view)
                    self._handle_idle_gest(inference_out)
            finally:
                # Tracking stops (or failed): end the active gestures too,
                # so that apps don't keep holding them, and bring a moving
                # joystick to rest, so that they don't keep moving the cursor
                now = get_now_ms()
                for out_msg in self._raw_gest_agg.end_all(now):
                    send_event(inference_out, out_msg)
                if self._joystick_agg:
                    rest = self._joystick_agg.stop(now)
                    if rest:
                        self._send_joystick(rest, inference_out)


class InferenceProcessor:
    """
    Estimates positions from face results with the gaze models. Each
    camera's frames go through its own model (`model_paths`, camera UID
    to model file; `model_path` for the others, default the base model),
    and through that model's run for the camera, both resolved once (see
    SystemIntrinsics.resolve_camera_run): `cameras` when the models load,
    others when their first frames arrive, with their specs from
    `camera_specs` ({camera_uid: spec}, see camera_specs_from_system) if
    known. Cameras sharing a model file share the model.
    """

    def __init__(
        self,
        model_path=None,
        cameras=None,
        camera_specs=None,
        model_paths=None,
    ):
        self._model_path = model_path or get_base_model_path()
        self._model_paths = dict(model_paths or {})
        self._cameras = list(cameras or [])
        self._camera_specs = dict(camera_specs or {})
        self._models = {}  # model file -> model
        self._routes = {}  # camera_uid -> (model, run id)
        self._device = None

    def initialize(self):
        self._models = {}
        self._routes = {}
        for camera_uid in self._cameras:
            self.route_for(camera_uid)
        if not self._models:
            self._model_at(self._model_path)

    def load_model(self, path):
        """Load a model into memory (defaults to GPU if available)."""
        return load_model(path=path)

    def _model_at(self, path):
        model = self._models.get(path)
        if model is None:
            logger.info("Loading gaze model %s", path)
            model = self._models[path] = self.load_model(path)
            self._device = next(model.parameters()).device
        return model

    def route_for(self, camera_uid):
        """The model and run the camera's frames go through."""
        route = self._routes.get(camera_uid)
        if route is None:
            path = self._model_paths.get(camera_uid, self._model_path)
            model = self._model_at(path)
            spec = self._camera_specs.get(camera_uid)
            run_id = model.system.resolve_camera_run(camera_uid, spec=spec)
            logger.info(
                "Camera %s goes through %s, run %i",
                camera_uid,
                os.path.basename(path),
                run_id,
            )
            route = self._routes[camera_uid] = (model, run_id)
        return route

    def model_for(self, camera_uid):
        return self.route_for(camera_uid)[0]

    def run_id_for(self, camera_uid):
        return self.route_for(camera_uid)[1]

    def _exec_model(self, result_arr):
        """
        Run the face results through their cameras' models, batched per
        model; the outputs are in the results' order.
        """
        routes = [self.route_for(header.camera) for header, _ in result_arr]
        groups = {}  # model -> (model, run ids, result indexes)
        for i, (model, run_id) in enumerate(routes):
            _, run_ids, indexes = groups.setdefault(id(model), (model, [], []))
            run_ids.append(run_id)
            indexes.append(i)

        rows = [None] * len(result_arr)
        keys = None
        for model, run_ids, indexes in groups.values():
            output = self._exec_one_model(
                model, [result_arr[i] for i in indexes], run_ids
            )
            keys = list(output)
            for j, i in enumerate(indexes):
                rows[i] = {k: v[j] for k, v in output.items()}
        return {k: torch.stack([row[k] for row in rows]) for k in keys}

    def _exec_one_model(self, model, result_arr, run_ids):

        # Build batched model input from face results
        landmarks, blendshapes, transforms = [], [], []
        for header, result in result_arr:
            _landmarks, _blendshapes, _transforms = result
            landmarks.append(_landmarks)
            blendshapes.append(_blendshapes)
            transforms.append(_transforms)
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

        # Model inference
        output = model(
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

        return output

    def _output_to_raw_position_arr(self, output, header_arr):

        # Extract batched outputs
        screen = output["screen"].tolist()
        eyes_pos = output["eyes_pos"].tolist()
        eyes_ori = output["eyes_ori"].tolist()
        head_pos = output["head_pos"].tolist()
        head_ori = output["head_ori"].tolist()
        canon_eyes_ori = output["canon_eyes_ori"].tolist()
        canon_head_ori = output["canon_head_ori"].tolist()

        # Create a raw position message for each result
        msg_arr = []
        assert len(screen) == len(header_arr)
        for i, header in enumerate(header_arr):
            _screen = screen[i]  # [3, 2]
            _eyes_pos = eyes_pos[i]  # [2, 3]
            _eyes_ori = eyes_ori[i]  # [2, 3]
            _head_pos = head_pos[i]  # [3]
            _head_ori = head_ori[i]  # [3]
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
            msg_arr.append(msg)

        return msg_arr

    def _get_positions_from_face_results(self, face_results):

        # Get pass incoming landmarker data to model and get output
        try:
            output = self._exec_model(face_results)
        except Exception:
            logger.exception("Inference model execution failed")
            return []

        # Extract output into an array of RawPosition messages
        header_arr = [header for header, _ in face_results]
        msg_arr = self._output_to_raw_position_arr(output, header_arr)

        return msg_arr

    @torch.inference_mode()
    def __call__(self, input_arr):
        """
        Process the given face/pose results and return raw positions.
        """
        if not self._models:
            raise RuntimeError("Model not loaded")
        assert isinstance(input_arr, (list, tuple))

        # Extract and process face results
        face_results = [x for x in input_arr if x[0].is_face_result]
        if face_results:
            output_arr = self._get_positions_from_face_results(face_results)
        else:
            output_arr = []

        return output_arr


def _sort_holding(input_arr, output_arr):
    """Sort output array into two buckets: holding and ready-to-send."""

    ready, holding = [], []

    if not input_arr:
        # No new input available, so everything is ready
        ready = list(output_arr)
        return ready, holding

    oldest_input_ts = min(h.timestamp for h, _ in input_arr)
    for out in output_arr:
        if out.timestamp > oldest_input_ts:
            # There are earlier messages that still
            # need to be processed and sent before
            # sending this one
            holding.append(out)
        else:
            # Safe to send
            ready.append(out)

    return ready, holding


# def _sort_holding_by_type(input_arr, output_arr):
#     """Separate arrays by message type and then sort holding."""

#     buckets = {
#         # Type to (input, output)
#         RawPosition: ([], []),
#         RawGesture: ([], []),
#         }

#     for h, _ in input_arr:
#         h.is_face_result
#         h.is_pose_result
#         in_arr, _ = buckets[type(msg)]
#         in_arr.append(msg)

#     for msg in output_arr:
#         _, out_arr = buckets[type(msg)]
#         out_arr.append(msg)

#     ready, holding = [], []
#     for in_arr, out_arr in buckets.items():
#         _ready, _holding = _sort_holding(in_arr, out_arr)
#         ready += _ready
#         holding += _holding

#     return ready, holding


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
        model_paths=None,
        cameras=None,
        camera_specs=None,
        filter_kwargs=None,
        gesture_kwargs=None,
        positions=True,
        lean_landmarks=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        # Cameras to estimate positions from (default: all); others, such as
        # extra cameras streamed only to be watched, are left out
        self._cameras = set(cameras) if cameras is not None else None

        if not (model_path or model_paths):
            logger.warning(
                "Model path not configured; using base model as fallback"
            )

        # Each camera's model, and what the settings know about the camera
        self._inf_proc = InferenceProcessor(
            model_path,
            cameras=cameras,
            camera_specs=camera_specs,
            model_paths=model_paths,
        )

        self._enable_gestures = gesture_kwargs is not False
        self._gest_proc = GestureProcessor(**(gesture_kwargs or {}))

        self._enable_filter = filter_kwargs is not False
        self._filter_kwargs = filter_kwargs or dict()

        # Whether to estimate screen positions from the face (not when the
        # body joystick alone drives the cursor)
        self._positions = positions

        # Landmarks that measure the body joystick's lean (None: no joystick)
        self._lean_landmarks = lean_landmarks

    def _tracked(self, input_arr):
        return _tracked_inputs(input_arr, self._cameras)

    def run(self, zmq_mgr):

        event_socket = subscribe_events(
            zmq_mgr, face_result=True, pose_result=True
        )

        sink_addr = get_event_sink_addr()
        inference_socket = zmq_mgr.connect("PUB", sink_addr)

        with self.new_exit_stack():
            landmark_server = self.enter_context(LandmarkDataServer())

            def get_input():
                landmark_arr = []
                for msg_type, msg in zmq_mgr.recv_all(
                    event_socket, max_count=50
                ):
                    header = LandmarkResultHeader.unpack(msg)
                    result = landmark_server.get_result(header, copy=True)
                    if result:
                        landmark_arr.append((header, result))
                return landmark_arr

            if self._enable_filter:
                self.start_thread(FilterWorker, **self._filter_kwargs)

            # Load pytorch models
            if self._positions:
                logger.debug("Initializing inference processor")
                self._inf_proc.initialize()
            if self._enable_gestures:
                logger.debug("Initializing gesture processor")
                self._gest_proc.initialize()
            else:
                logger.debug("Gesture processor disabled")

            # For holding incoming face/pose landmark messages for processing
            input_arr = []

            # In an effort to keep all outgoing messages in chronological
            # order, here we utilize a "holding" area for output messages
            # that are known to be out-of-sync with older incoming messages
            holding_arr = []

            while self.keep_running():
                if input_arr or event_socket.poll(200):
                    # Receive and unpack as many landmark messages as available
                    input_arr += get_input()

                    # Process all results (batched where possible)
                    tracked = self._tracked(input_arr)
                    output_arr = []
                    if self._positions:
                        output_arr += self._inf_proc(tracked)
                    if self._lean_landmarks:
                        landmark_set = self._lean_landmarks
                        output_arr += _lean_messages(tracked, landmark_set)
                    if self._enable_gestures:
                        output_arr += self._gest_proc(input_arr)

                    # Take a quick peak for additional input messages that
                    # may have arrived in the meantime. Overwrite the old
                    # input array.
                    input_arr = get_input()

                    # Compare output timestamps to new incoming timestamps.
                    # If any are out-of-sync, delay them until next iteration.
                    # Note that this method makes no effort to distinguish
                    # between the different types of I/O. It's all sorted
                    # together from a single bucket. As such, messages that
                    # originate from the faster landmarker (pose?) will be
                    # delayed in many cases until the slowest landmarker has
                    # finished its work on the same camera frames. If this
                    # additional delay becomes a problem in the future, then
                    # this method may need revisited.
                    output_arr += holding_arr
                    output_arr, holding_arr = _sort_holding(
                        input_arr, output_arr
                    )

                    # Send sorted output messages over socket
                    output_arr = sorted(output_arr, key=lambda x: x.timestamp)
                    for msg in output_arr:
                        send_event(inference_socket, msg)


def _tracked_inputs(input_arr, cameras):
    if cameras is None:
        return input_arr
    return [item for item in input_arr if item[0].camera in cameras]


def _lean_messages(input_arr, landmark_set):
    """
    RawLean messages among landmark results: from the face results' head
    pose for the "face" landmark set, else from the pose results.
    """
    msg_arr = []
    for header, result in input_arr:
        if landmark_set == "face" and header.is_face_result:
            _, _, transform = result
            features = face_lean_features(transform)
        elif landmark_set != "face" and header.is_pose_result:
            landmarks, _ = result
            features = lean_features(landmarks, landmark_set)
        else:
            continue
        if features is not None:
            msg = RawLean(header.camera, header.timestamp, *features)
            msg_arr.append(msg)
    return msg_arr


def _test():

    import time

    agg = RawPositionAggregator()

    for i in range(3):
        for cam in ("1234", "3456", "3456e"):
            msg = RawPosition(
                cam,
                int(time.time() * 1000 + i),
                RawPositionPart(  # left eye
                    screen=(6 + i, 5 + i),
                    pos=(1, 2, 3),
                    ori=(2, 3, 4),
                    rel_ori=(3, 4, 5),
                ),
                RawPositionPart(  # right eye
                    screen=(6 + i, 5 - 2 * i),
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


if __name__ == "__main__":
    _test()
