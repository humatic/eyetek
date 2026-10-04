import logging
import numpy as np
# import queue
import rich
import time

from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtGui import QPainter

from eyetek.server.camera import CameraInfo
from eyetek.server.dwell import DwellAccumulator
from eyetek.server.messages import FilteredPosition, DiscreteGesture
from ..utils import find_latest_calib_model, get_abs_origin, get_screen_ppcm


logger = logging.getLogger(__name__)


TRACK_MODE_BOTH = 'Head + Eyes'
TRACK_MODE_HEAD = 'Head'
TRACK_MODE_EYES = 'Eyes'
TRACK_MODES = [
    TRACK_MODE_BOTH,
    TRACK_MODE_HEAD,
    TRACK_MODE_EYES,
    ]

DEFAULT_TRACK_MODE = TRACK_MODE_BOTH

DEFAULT_TRACK_MODE_WEIGHTS = {
    TRACK_MODE_BOTH: [1, 1, 3],
    TRACK_MODE_HEAD: [0, 0, 1],
    TRACK_MODE_EYES: [1, 1, 0],
}

DEFAULT_SENS_SCALES = {
    TRACK_MODE_BOTH: 1.5,
    TRACK_MODE_HEAD: 1.8,
    TRACK_MODE_EYES: 1.0,
}


def clamp_to_region(pos, region, margin=None):

    x, y = pos
    m = margin or 0
    left, top, w, h = region
    right = left + w
    bot = top + h
    assert m >= 0 and w > 0 and h > 0

    # Clamp pointer position to region
    pos = (
        min(max(x, left), right),
        min(max(y, top), bot))

    # Indicate if clamped position is suitable to use or too far out
    xok = left - m <= x and x <= right + m
    yok = top - m <= y and y <= bot + m
    pos_ok = xok and yok

    return pos, pos_ok


class PredToCursor:

    def __init__(
            self,
            main_window,
            dwell_kwargs=None,
            sens_scale=None,
            ):
        self.main_window = main_window
        self.ppcm = get_screen_ppcm()

        self.sens_scale = sens_scale or 1

        self._dwell_acc = DwellAccumulator(**(dwell_kwargs or {}))
        self._reset_dwell = False

        self._cached_xy = (None, None)  # timestamp, xy
        self._cached_dwell = (None, None)  # timestamp, dwell

    def __call__(self, pred, widget, dwell=False):
        xy = self.get_cursor_xy(pred, widget)
        if dwell:
            dwell = None
            if xy is not None:
                dwell = self.track_dwell(xy, pred['pos'].timestamp)
            return xy, dwell
        return xy

    @classmethod
    def clamp_to_region(cls, *args, **kwargs):
        return clamp_to_region(*args, **kwargs)

    def _get_filtered_pos(self, pred):
        if not pred:
            return None
        return pred.get('pos', None)  # FilteredPosition object or None

    def get_cursor_xy(self, pred, widget):

        # Get absolute eye and head positions in cm
        fpos = self._get_filtered_pos(pred)
        if not fpos:
            return None

        # Avoid duplicate computations
        if fpos.timestamp == self._cached_xy[0]:
            return self._cached_xy[1]

        # Get combined/mixed position of head and eyes
        xy = np.array(fpos.mixed_pos, dtype=float)

        # Get dimensions of widget within monitor setup
        origin = get_abs_origin(self.main_window, widget)
        width = widget.width()
        height = widget.height()
        center = (width / 2, height / 2)
        # print('origin:', origin)
        # print('center:', center)

        # Convert absolute positions to pixel space relative to widget
        xy *= self.ppcm
        xy -= origin

        # Apply sensitivity scaling
        xy = self.sens_scale * (xy - center) + center

        # Cache result
        self._cached_xy = (fpos.timestamp, xy.copy())

        return xy

    def reset_dwell(self):
        """
        Can be called by other thread to manually reset dwell status, for
        example during calibration routine.
        """
        ts = self._cached_dwell[0]
        self._cached_dwell = (ts, 0.0)  # timestamp, dwell
        self._reset_dwell = True

    def track_dwell(self, xy, timestamp_ms):

        # Track dwell activation
        if self._reset_dwell:
            self._dwell_acc.reset()
            self._reset_dwell = False

        # Very important to avoid duplicate computations
        if timestamp_ms == self._cached_dwell[0]:
            return self._cached_dwell[1]

        # We need to scale the xy screen coordinate back to centimeters
        # so that the dwell effect is consistent across monitors, setups, etc.
        xy_cm = xy / self.ppcm
        timestamp_s = timestamp_ms / 1000
        dwell = self._dwell_acc(timestamp_s, xy_cm)

        # Cache result
        self._cached_dwell = (timestamp_ms, dwell)

        return dwell


class BaseApp(QObject):

    TRACK_MODES = TRACK_MODES
    DEFAULT_TRACK_MODE = DEFAULT_TRACK_MODE

    _finalize_signal = Signal()

    def __init__(
            self,
            main_window,
            *args,
            fullscreen=False,
            model_path=None,
            track_mode=None,
            cameras=None,
            dwell_kwargs=None,
            smoothing=None,
            **kwargs):

        super().__init__(*args, **kwargs)

        self.main_window = main_window
        self.fullscreen = fullscreen

        # Find latest calibrated model
        model_path = model_path or find_latest_calib_model()
        if not model_path:
            logger.warning('No available model')
        self._model_path = model_path

        # Tracking mode (head+eyes, eyes only, head only)
        self.track_mode = track_mode or DEFAULT_TRACK_MODE
        if self.track_mode not in TRACK_MODES:
            raise RuntimeError('Invalid tracking mode')
        sens_scale = DEFAULT_SENS_SCALES[self.track_mode]
        self.pred_to_curs = PredToCursor(
            self.main_window,
            sens_scale=sens_scale,
            dwell_kwargs=dwell_kwargs,
            )

        mix_weights = DEFAULT_TRACK_MODE_WEIGHTS[self.track_mode]

        self._pos_recency = 0
        self._max_recency = 3
        self._latest_pred = {}

        # Connect signals using QueuedConnection to prevent UI hanging
        self._finalize_signal.connect(self.finalize, Qt.QueuedConnection)

        if isinstance(cameras, CameraInfo):
            cameras = [cameras]
        self._cameras = cameras

        self._landmark_kwargs = dict(
            face=True,
            pose=True,
            )
        self._filter_kwargs = dict(
            fuse_kwargs=None,
            mixer_kwargs=dict(
                weights=mix_weights,
                adaptive_thresh=smoothing,
                ),
            )
        self._gesture_kwargs = dict()

    @property
    def bridge(self):
        return self.main_window.bridge

    @property
    def server_mgr(self):
        return self.main_window.server_mgr

    def send_target_event(self, *args, **kwargs):
        return self.main_window.send_target_event(*args, **kwargs)

    def start(self):
        kwargs = dict(
            # Note: these kwargs are passed directly to ServerInstance
            cameras=self._cameras,
            landmark_kwargs=self._landmark_kwargs,    # to LandmarkWorker
            inference_kwargs=dict(                    # to InferenceWorker
                model_path=self._model_path,
                filter_kwargs=self._filter_kwargs,    # to FilterWorker
                gesture_kwargs=self._gesture_kwargs,  # to GestureProcessor
                ),
            # broadcast_video=False,
            # plugins=None,
            # public=True,
            )
        rich.print('[bold]Stream settings:[/bold]', kwargs)
        self.bridge.start_stream.emit(kwargs, [])

    def stop(self):
        self.bridge.stop_stream.emit({}, [])

    def handle_paint_event(self, widget):
        with QPainter(widget) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(widget.rect(), Qt.white)
            self.render(widget, painter)

    def render(self, widget, painter):
        raise NotImplementedError

    def get_latest_pred(self):
        return dict(self._latest_pred)

    def on_new_event(self, msg_type, msg):

        now = time.perf_counter()

        if isinstance(msg, FilteredPosition):

            # Track latest valid data time
            self._pos_recency = now

            # Save filtered position
            self._latest_pred.update(pos=msg)

        elif now - self._pos_recency > self._max_recency:
            # Clear position if now stale
            self._latest_pred.update(pos=None)

        if isinstance(msg, DiscreteGesture):
            self._latest_pred.update(gest=msg)

        # # Compute gestures
        # gestures = gest_proc(
        #     face_blendshapes=blendshapes,
        #     face_transforms=transforms,
        #     )

        # # Save predictions
        # self.latest_pred.update(
        #     eyes=eyes,
        #     head=head,
        #     face_gest=gestures,
        #     eyes_dwell=eyes_dwell,
        #     )

        # # If new pose result available
        # if pose_result:

        #     # Track latest data time
        #     pose_result_recency = time.time()
        #     try:
        #         landmarks = pose_result['pose_result'].pose_landmarks[0]
        #     except IndexError:
        #         pass
        #     else:
        #         gestures = gest_proc(pose_landmarks=landmarks)
        #         self.latest_pred['pose_gest'] = gestures

        # else:
        #     # Clear positions if now stale
        #     if time.time() - pose_result_recency > self._max_recency:
        #         self.latest_pred['pose_gest'] = None

    @property
    def camera_ready(self):
        return self.server_mgr.is_streaming

    def emit_finalize_signal(self):
        self._finalize_signal.emit()

    def finalize(self):
        """Called when finalize signal emitted"""
        pass
