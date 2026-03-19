import logging
import numpy as np
import torch

from collections import deque
from enum import Enum
from scipy.special import softmax

from eyetek.common import ZmqProcMethod

from .addresses import (
    LANDMARK_PUB_ADDR, INFERENCE_SINK_ADDR, INFERENCE_PUB_ADDR)
from .assets import get_base_model_path
# from .dwell import DwellFilter
from .gestures import GestureProcessor
from .landmarker import LandmarkDataServer
from .messages import (
    CameraUid,
    LandmarkResultHeader,
    FilteredPosition,
    RawGesture,
    RawPosition,
    RawPositionPart,
    )
from .model import load_model

logger = logging.getLogger(__name__)


class InferenceMessageType(Enum):

    RAW_POSITION = b'\x01'
    FILTERED_POSITION = b'\x02'
    RAW_GESTURE = b'\x03'
    FILTERED_GESTURE = b'\x04'


class SmoothCoords:

    def __init__(self, alpha=0.3, win_len=15):
        if alpha <= 0:
            raise ValueError('alpha must be strictly positive')
        self._alpha = alpha  # higher alpha results in more smoothing
        self._window = deque(maxlen=win_len)
        self._max_ts_ms = 0  # milliseconds, int
        self._max_ts = 0     # seconds, float

    def __call__(self, coord, timestamp_ms, variance):
        assert isinstance(coord, (tuple, list))
        assert isinstance(timestamp_ms, int)
        assert isinstance(variance, (float, int))

        # Convert millisecond timestamp to seconds
        ts = timestamp_ms / 1000

        # Track most recent timestamp
        if self._max_ts < ts:
            self._max_ts = ts
            self._max_ts_ms = timestamp_ms

        # Invert the variance
        if variance <= 0:
            raise ValueError('Variance must be strictly positive')
        iv = 1 / variance

        # Append new data to window
        self._window.append((coord, ts, iv))

        # Get window as numpy arrays
        C, ts_arr, iv_arr = zip(*self._window)
        C = np.array(C)
        ts_arr = np.array(ts_arr)
        iv_arr = np.array(iv_arr)

        # Obtain coefficients for weighted mean by taking softmax of all
        # negative time deltas (relative to most recent time). Weights add
        # up to one and more recent coordinates will have higher weights.
        # Use in-place operations where possible.
        ts_arr -= self._max_ts
        ts_arr /= self._alpha
        w = softmax(ts_arr)

        # Multiply weights by inverse variance. This allows us to scale the
        # custom time-based weights by the inference precision. Use in-place
        # operations where possible.
        # iv_arr /= iv_arr.sum()  # redundant, so commenting out
        w *= iv_arr
        w /= w.sum()

        # Compute weighted mean
        mean = w @ C

        return mean, self._max_ts_ms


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


class Aggregator:

    def __init__(
            self,
            weights=None,
            smooth_kwargs=None,
            ):
        # Weights for left eye, right eye, and head
        weights = (1, 1, 1)  # equally weighted by default
        self._weights = _validate_weights(weights)
        logger.debug(
            'Aggregator weights: l=%0.3f r=%0.3f h=%0.3f', *self._weights)
        smooth_kwargs = smooth_kwargs or {}
        self._smooth = SmoothCoords(**smooth_kwargs)

        # if dwell_kwargs is None:
        #     self._dwell_filter = lambda x: None
        # else:
        #     rich.print(dwell_kwargs)
        #     self._dwell_filter = DwellFilter(**dwell_kwargs)

        # # Track dwell activation
        # if self._reset_dwell:
        #     try:
        #         # print('Resetting!!!!')
        #         self._dwell_filter.reset()
        #     except AttributeError:
        #         pass
        #     self._reset_dwell = False
        # eyes_dwell = self._dwell_filter(eyes)

        # self._reset_dwell = False  # flag to avoid threading issues

    def _combine_coord(self, raw_pos):
        xl, yl = raw_pos.eye_l.screen
        xr, yr = raw_pos.eye_r.screen
        xh, yh = raw_pos.head.screen
        wl, wr, wh = self._weights
        x = wl*xl + wr*xr + wh*xh
        y = wl*yl + wr*yr + wh*yh
        return x, y

    def proc_raw_pos(self, socket, raw_pos):
        coord = self._combine_coord(raw_pos)
        # TODO: obtain a per-camera estimate of variance
        coord, ts = self._smooth(coord, raw_pos.timestamp, 1)
        msg = FilteredPosition(ts, coord)
        print(msg)
        msg_type = InferenceMessageType.FILTERED_POSITION.value
        socket.send_multipart([msg_type, msg.pack()])


class FilterWorker(ZmqProcMethod):

    def __init__(self, *args, aggregator=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._aggregator = aggregator or Aggregator()

    def run(self, zmq_mgr):

        RAW_POSITION = InferenceMessageType.RAW_POSITION.value
        RAW_GESTURE = InferenceMessageType.RAW_GESTURE.value

        filter_ = [RAW_POSITION, RAW_GESTURE]
        inference_in = zmq_mgr.subscribe(INFERENCE_PUB_ADDR, filter_)
        inference_out = zmq_mgr.connect('PUB', INFERENCE_SINK_ADDR)

        with self.new_exit_stack():

            while self.keep_running():

                if inference_in.poll(200):
                    msg_type, msg = inference_in.recv_multipart()

                    if msg_type == RAW_POSITION:
                        raw_pos = RawPosition.unpack(msg)
                        self._aggregator.proc_raw_pos(inference_out, raw_pos)

                    elif msg_type == RAW_GESTURE:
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

    def get_camera_run_id(self, cam_uid):
        assert isinstance(cam_uid, CameraUid)
        # tup = tuple(CameraUid)
        return 0  # TODO

    def proc_face_results(self, socket, result_arr):
        """
        """

        # Build batched model input from face results
        landmarks, blendshapes, transforms, run_ids = [], [], [], []
        for cam_uid, header, result in result_arr:
            _landmarks, _blendshapes, _transforms = result
            landmarks.append(_landmarks)
            blendshapes.append(_blendshapes)
            transforms.append(_transforms)
            run_ids.append(self.get_camera_run_id(cam_uid))
        landmarks = np.stack(landmarks, 0)
        blendshapes = np.stack(blendshapes, 0)
        transforms = np.stack(transforms, 0)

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
                cam_uid,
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
            msg_type = InferenceMessageType.RAW_POSITION.value
            socket.send_multipart([msg_type, msg.pack()])

        # Compute facial gestures
        for cam_uid, header, result in result_arr:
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
                self._send_gesture(socket, cam_uid, header, sig)

    def proc_pose_results(self, socket, result_arr):
        """
        """

        # Compute pose gestures
        for cam_uid, header, result in result_arr:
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
                self._send_gesture(socket, cam_uid, header, sig)

    def _send_gesture(self, socket, cam_uid, header, sig):
        # Convert to bytes and send over socket
        msg = RawGesture(
            camera=cam_uid,
            type=sig.type.value,
            id=sig.id,
            timestamp=header.timestamp,
            )
        msg_type = InferenceMessageType.RAW_GESTURE.value
        socket.send_multipart([msg_type, msg.pack()])

    def __call__(self, socket, result_arr):
        """
        Process the given face/pose results and send all final inference
        messages over the given socket.
        """
        if not self._model:
            raise RuntimeError('Model not loaded')
        assert isinstance(result_arr, (list, tuple))

        # Extract and process face results
        face_results = [x for x in result_arr if x[1].is_face_result]
        if face_results:
            self.proc_face_results(socket, face_results)

        # Extract and process pose results
        pose_results = [x for x in result_arr if x[1].is_pose_result]
        if pose_results:
            self.proc_pose_results(socket, pose_results)


class InferenceWorker(ZmqProcMethod):

    """
    Reads incoming landmark data and infers raw position and gesture signals.
    The input is batched before passing to the positioning model. No attempt
    is made to merge outputs from different cameras/ sources. See FilterWorker
    for post-processing and merging logic.
    """

    def __init__(self, *args, processor=None, model_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        model_path = model_path or get_base_model_path()
        self._processor = processor or InferenceProcessor(model_path)

    def run(self, zmq_mgr):

        landmark_socket = zmq_mgr.subscribe(LANDMARK_PUB_ADDR)
        inference_socket = zmq_mgr.connect('PUB', INFERENCE_SINK_ADDR)

        with self.new_exit_stack():

            landmark_server = self.enter_context(LandmarkDataServer())

            # Load pytorch model
            self._processor.initialize()

            while self.keep_running():

                if landmark_socket.poll(200):

                    # Receive and unpack all available landmark messages
                    result_arr = []
                    for cam_uid, header in zmq_mgr.recv_all(landmark_socket, max_count=50):  # noqa: E501
                        cam_uid = CameraUid.unpack(cam_uid)
                        header = LandmarkResultHeader.unpack(header)
                        result = landmark_server.get_result(header, copy=True)
                        if result:
                            result_arr.append((cam_uid, header, result))

                    # Process all results as a single batch
                    self._processor(inference_socket, result_arr)


class InferenceManager(ZmqProcMethod):

    def __init__(
            self,
            *args,
            model_path=None,
            inference_kwargs=None,
            filter_kwargs=None,
            **kwargs):
        super().__init__(*args, **kwargs)

        self._enable_inference = inference_kwargs is not False
        self._inference_kwargs = inference_kwargs or dict(
            model_path=model_path)

        self._enable_filter = filter_kwargs is not False
        self._filter_kwargs = filter_kwargs or dict()

    def run(self, zmq_mgr):

        sink = zmq_mgr.bind('XSUB', INFERENCE_SINK_ADDR)
        pub = zmq_mgr.bind('XPUB', INFERENCE_PUB_ADDR)
        poller = zmq_mgr.get_poller(sink, pub)

        with self.new_exit_stack():

            if self._enable_inference:
                self.start_thread(InferenceWorker, **self._inference_kwargs)

            if self._enable_filter:
                self.start_thread(FilterWorker, **self._filter_kwargs)

            while self.keep_running():

                events = dict(poller.poll(200))
                if sink in events:
                    parts = sink.recv_multipart()
                    pub.send_multipart(parts)
                if pub in events:
                    # Subscriptions must be proxied upstream
                    parts = pub.recv_multipart()
                    sink.send_multipart(parts)


# if __name__ == '__main__':

#     smooth = SmoothCoords(alpha=0.3)

#     ts_arr = [int(t) for t in np.linspace(0, 3000, 15)]
#     for i, ts in enumerate(ts_arr):
#         x = smooth((i+1, 2-i), ts, 1+i/5)
#         print(x)
