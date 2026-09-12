import logging
import multiprocessing as mp
import numpy as np
# import queue
import rich
import time

from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtGui import QPainter

from eyetek.common import get_now_ms
from eyetek.server.camera import list_opencv_cameras
from eyetek.server.dwell import DwellFilter
from eyetek.server.messages import FilteredPosition
from ..signal_bridge import SignalBridgeMixin, SignalBridgeLoop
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


def _normalize_mix_weights(w_arr):
    w_arr = np.asarray(w_arr, dtype=float)
    sum_ = w_arr.sum()
    assert sum_ > 0
    w_arr /= sum_
    return w_arr


DEFAULT_TRACK_MODE_WEIGHTS = {
    TRACK_MODE_BOTH: _normalize_mix_weights([1, 1, 2]),
    TRACK_MODE_HEAD: _normalize_mix_weights([0, 0, 1]),
    TRACK_MODE_EYES: _normalize_mix_weights([1, 1, 0]),
}


class AdaptiveXYFilter:

    def __init__(self, threshold):
        """
        Spatially adaptive filter. It's a nonlinear adaptive exponential
        filter that uses the distance between the incoming point and the
        current filtered point to decide how much of the new point to accept.

        Small jittery movements should be suppressed, while allowing larger
        movements to pass through unchanged.

        Parameters
        ----------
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
        t2 = self.threshold ** 2

        # Normalized distance squared.
        r2 = min(dist2 / t2, 1.0)

        # Smoothstep: 0 -> no update, 1 -> full update.
        alpha = r2 * (3.0 - 2.0 * r2)

        self._y += alpha * delta

        # Above the threshold, explicitly pass through.
        if dist2 >= t2:
            self._y = point

        return self._y.copy()


class PredToCursor:

    def __init__(
            self,
            main_window,
            track_mode=DEFAULT_TRACK_MODE,
            eyes_sens=1,
            head_sens=1.8,
            mix_ratio=0.6,
            dwell_kwargs=None,
            ):
        self.main_window = main_window
        self.track_mode = track_mode
        self.ppcm = get_screen_ppcm()

        self.sens_scales = np.array(
            [eyes_sens, eyes_sens, head_sens], dtype=float)
        self.mix_weights = DEFAULT_TRACK_MODE_WEIGHTS[self.track_mode]

        self._dwell_filter = DwellFilter(**(dwell_kwargs or {}))
        self._reset_dwell = False

        self._cached_xy = (None, None)  # timestamp, xy
        self._cached_dwell = (None, None)  # timestamp, dwell

        self.adaptive_xy_filter = AdaptiveXYFilter(100)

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

        # All 3 coords as single numpy array
        coords = np.array([
            fpos.eye_l_coord, fpos.eye_r_coord, fpos.head_coord], dtype=float)
        vars_ = np.array([
            fpos.eye_l_var, fpos.eye_r_var, fpos.head_var], dtype=float)

        # Get dimensions of widget within monitor setup
        origin = get_abs_origin(self.main_window, widget)
        width = widget.width()
        height = widget.height()
        center = (width / 2, height / 2)
        # print('origin:', origin)
        # print('center:', center)

        # Convert absolute positions to pixel space relative to widget
        coords *= self.ppcm
        coords -= origin

        # Apply sensitivity scaling
        coords = self.sens_scales[:, None] * (coords - center) + center

        # Create combination of weights
        precision = 1 / np.maximum(vars_, 1e-6)
        weights = precision * self.mix_weights[:, None]
        weight_sum = weights.sum(axis=0)
        assert len(weight_sum) == 2 and not np.any(weight_sum <= 0)
        weights /= weight_sum

        # Get final coord value
        xy = (weights * coords).sum(axis=0)

        # Reduce small-scale jitter
        xy = self.adaptive_xy_filter(xy)

        # Cache result
        self._cached_xy = (fpos.timestamp, xy.copy())

        return xy

    def reset_dwell(self):
        """
        Can be called by other thread to manually reset dwell status, for
        example during calibration routine.
        """
        self._reset_dwell = True

    def track_dwell(self, xy, timestamp_ms):

        # Track dwell activation
        if self._reset_dwell:
            self._dwell_filter.reset()
            self._reset_dwell = False

        # Very important to avoid duplicate computations
        if timestamp_ms == self._cached_dwell[0]:
            return self._cached_dwell[1]

        # We need to scale the xy screen coordinate back to centimeters
        # so that the dwell effect is consistent across monitors, setups, etc.
        dwell = self._dwell_filter(xy, timestamp_ms, scale=self.ppcm)

        # Cache result
        self._cached_dwell = (timestamp_ms, dwell)

        return dwell


class BaseApp(SignalBridgeMixin, QObject):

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
            camera=None,
            cam_kwargs=None,
            dwell_kwargs=None,
            **kwargs):

        super().__init__(*args, stop_event=mp.Event(), **kwargs)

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
        self.pred_to_curs = PredToCursor(
            self.main_window,
            track_mode=self.track_mode,
            dwell_kwargs=dwell_kwargs,
            )

        self._pos_recency = 0
        self._max_recency = 3
        self._latest_pred = {}

        # Connect signals using QueuedConnection to prevent UI hanging
        self._finalize_signal.connect(self.finalize, Qt.QueuedConnection)

        # TODO: remove/replace
        rich.print('[red]camera[/red]', camera)
        rich.print('[red]cam_kwargs[/red]', cam_kwargs)

        self._cameras = list_opencv_cameras()  # TODO
        self._landmark_kwargs = dict(
            face=True,
            pose=True,
            )
        self._filter_kwargs = dict(
            fuse_kwargs=None,
            )

    @property
    def results(self):
        rich.print('[red]BaseApp.results[/red]')

    def get_server_manager(self):
        return self.main_window.server_mgr

    def start(self):
        self.start_exit_stack()
        self.start_thread(
            SignalBridgeLoop,
            bridge=self.bridge,
            subscribe=dict(  # subscribe to all position and gesture events
                raw_position=True,
                raw_gesture=True,
                position=True,
                gesture=True,
                ),
            )
        self.bridge.start_stream.emit(dict(
            # Note: these kwargs are passed directly to ServerInstance
            cameras=self._cameras,
            landmark_kwargs=self._landmark_kwargs,  # passed to LandmarkWorker
            inference_kwargs=dict(                  # passed to InferenceWorker
                model_path=self._model_path,
                filter_kwargs=self._filter_kwargs,  # passed to FilterWorker
                # processor=None,
                ),
            # broadcast_video=False,
            # plugins=None,
            # public=True,
            ), [])

    def stop(self):
        self.trigger_stop_event()
        self.stop_exit_stack()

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
        server_mgr = self.get_server_manager()
        return server_mgr.is_streaming

    def get_time_ms(self):
        return get_now_ms()

    def set_context(self, *args, **kwargs):
        # self._cam_thread.set_context(*args, **kwargs)
        # rich.print('[red]TODO: set_context[/red]')
        pass

    @classmethod
    def save_results(cls, *args, **kwargs):
        # save_recording(*args, **kwargs)
        rich.print('[red]TODO: save_results[/red]')

    def emit_finalize_signal(self):
        self._finalize_signal.emit()

    def finalize(self):
        """Called when finalize signal emitted"""
        pass


# -------------------------------------- #

# AUTO_CLEAR_EXPIRY = 5000  # auto-clear records older than this delta (ms)


# def _get_item(q):
#     try:
#         return q.get_nowait()
#     except queue.Empty:
#         return None


# class CameraResults:

#     def __init__(self):
#         self.face_working = False
#         self.pose_working = False
#         self._results = dict()
#         self._results_lock = threading.Lock()
#         self._face_queue = queue.Queue()
#         self._pose_queue = queue.Queue()
#         self._last_face_ms = 0
#         self._last_pose_ms = 0

#     def set(self, t, d):
#         with self._results_lock:
#             self._results[t] = d

#     def clear(self, expiry=None):
#         with self._results_lock:
#             if expiry is None:
#                 self._results.clear()
#             else:
#                 self._results = {
#                     t: d for t, d in self._results.items() if t > expiry}

#     def auto_clear(self):
#         self.clear(expiry=AUTO_CLEAR_EXPIRY)

#     def get_all(self, clear=False):
#         with self._results_lock:
#             results = dict(self._results)  # copy
#             if clear:
#                 self._results.clear()
#         return results

#     def get_face_result(self):
#         return _get_item(self._face_queue)

#     def get_pose_result(self):
#         return _get_item(self._pose_queue)

#     def face_result_callback(self, result, output_image, timestamp_ms):
#         """
#         result: FaceLandmarkerResult
#         output_image: mp.Image
#         timestamp_ms: int
#         """
#         self.face_working = True
#         d = self._results.get(timestamp_ms,  None)
#         if d is not None:
#             d['face_result'] = result
#             d['face_image_shape'] = tuple(output_image.numpy_view().shape)
#             if self._last_face_ms <= timestamp_ms:
#                 self._face_queue.put_nowait(d)
#                 self._last_face_ms = timestamp_ms

#     def pose_result_callback(self, result, output_image, timestamp_ms):
#         """
#         result: PoseLandmarkerResult
#         output_image: mp.Image
#         timestamp_ms: int
#         """
#         self.pose_working = True
#         d = self._results.get(timestamp_ms,  None)
#         if d is not None:
#             d['pose_result'] = result
#             d['pose_image_shape'] = tuple(output_image.numpy_view().shape)
#             if self._last_pose_ms <= timestamp_ms:
#                 self._pose_queue.put_nowait(d)
#                 self._last_pose_ms = timestamp_ms


# class CameraThread(threading.Thread):

#     def __init__(
#             self,
#             camera=None,
#             face=True,
#             pose=False,
#             frames=False,
#             auto_clear=True,
#             video_out_path=None,
#             ):
#         super().__init__(daemon=True, name='camera')
#         self._camera = camera
#         self._face = face
#         self._pose = pose
#         self._frames = frames
#         self._auto_clear = auto_clear
#         self._video_out_path = video_out_path
#         self._stopping = False
#         self._camera_working = False
#         self._current_context = {}
#         self.results = CameraResults()
#         self.platform_info = None

#     def stop(self):
#         self._stopping = True

#     def is_working(self):
#         return (
#             self._camera_working and
#             (self.results.face_working or not self._face) and
#             (self.results.pose_working or not self._pose))

#     def set_platform_info(self, camera):
#         self.platform_info = get_platform_info(camera)

#     def set_context(self, context):
#         assert isinstance(context, dict)
#         self._current_context = dict(context)

#     def run(self):

#         # Get additional camera info
#         camera = self._camera or 0
#         if isinstance(camera, int):
#             # Retrieve cached camera list
#             camera_list = get_camera_list(refresh=False)
#             camera = next(
#                 (cam for cam in camera_list if cam.index == camera), None)
#         if not isinstance(camera, CameraInfo):
#             raise RuntimeError('Invalid camera: %s' % camera)

#         with ExitStack() as stack:

#             # Connect to web camera
#             cap = stack.enter_context(open_camera(camera.index))

#             # TODO: Try increasing the frame dimensions. OpenCV's default
#             # frame size is 640 x 480, even if the webcam supports higher
#             # resolutions.
#             # cap.get(cv.CAP_PROP_FRAME_WIDTH)
#             # cap.get(cv.CAP_PROP_FRAME_HEIGHT)
#             # ret = cap.set(cv.CAP_PROP_FRAME_WIDTH, new_width)
#             # ret = cap.set(cv.CAP_PROP_FRAME_HEIGHT, new_height)

#             # Collect some info about the camera
#             self.set_platform_info(camera)
#             assert cap.getBackendName() == camera.backend_name
#             print(f'Using {camera.backend_name} camera backend')

#             # Optionally open output video file to stream camera frames
#             writer = None
#             if self._video_out_path:
#                 writer = stack.enter_context(
#                     open_video_writer(cap, self._video_out_path))

#             # Load the face landmarker if indicated
#             face_landmarker = None
#             if self._face:
#                 face_landmarker = stack.enter_context(
#                     ThrottledFaceLandmarker(self.results.face_result_callback))

#             # Load the pose landmarker if indicated
#             pose_landmarker = None
#             if self._pose:
#                 pose_landmarker = stack.enter_context(
#                     ThrottledPoseLandmarker(self.results.pose_result_callback))

#             last_timestamp_ms = 0
#             last_auto_clear_ms = 0
#             while not self._stopping:

#                 # Save copy of context dict immediately before camera read
#                 context = dict(self._current_context)

#                 # Capture frame-by-frame
#                 ret, frame = cap.read()
#                 if not ret:
#                     print("Can't receive frame (stream end?). Exiting ...")
#                     break
#                 self._camera_working = True

#                 # Get unique millisecond timestamp for frame
#                 timestamp_ms = get_time_ms()
#                 if timestamp_ms <= last_timestamp_ms:
#                     continue
#                 last_timestamp_ms = timestamp_ms
#                 context['timestamp_ms'] = timestamp_ms

#                 # Convert from BGR to RGB
#                 frame_rgb = cv.cvtColor(frame, cv.COLOR_BGR2RGB)
#                 if self._frames:
#                     context['cv_frame'] = frame_rgb

#                 # Convert the OpenCV frame to a MediaPipe Image object
#                 mp_image = cv_to_mp(frame_rgb)
#                 if self._frames:
#                     context['mp_image'] = mp_image

#                 # Try to auto-clear results every second if indicated
#                 if self._auto_clear and last_auto_clear_ms + 1000 < timestamp_ms:  # noqa: E501
#                     self.results.auto_clear()
#                     last_auto_clear_ms = timestamp_ms

#                 # Save context to results dict
#                 self.results.set(timestamp_ms, context)

#                 # Send live image data to perform face/ pose landmarking
#                 if face_landmarker and face_landmarker.is_ready():
#                     face_landmarker.detect_async(mp_image, timestamp_ms)
#                 if pose_landmarker and pose_landmarker.is_ready():
#                     pose_landmarker.detect_async(mp_image, timestamp_ms)

#                 # Stream video recording
#                 if writer:
#                     writer.write(frame)


# class BaseCameraApp(QObject):

#     _finalize_signal = Signal()

#     def __init__(
#             self,
#             main_window,
#             *args,
#             camera=None,
#             cam_kwargs=None,
#             fullscreen=False,
#             **kwargs):
#         super().__init__(*args, **kwargs)
#         self.main_window = main_window
#         self.fullscreen = fullscreen
#         self.screen_params = None
#         self._cam_kwargs = cam_kwargs or {}
#         self._cam_thread = None
#         if camera is not None:
#             self._cam_kwargs['camera'] = camera

#         self._finalize_signal.connect(self.finalize, Qt.QueuedConnection)

#     @property
#     def results(self):
#         return self._cam_thread.results

#     def start(self):
#         self.screen_params = get_screen_params()
#         self.start_camera()

#     def stop(self):
#         self.stop_camera()

#     def start_camera(self):
#         if self._cam_thread:
#             raise RuntimeError('Camera thread already instantiated')
#         self._cam_thread = CameraThread(**self._cam_kwargs)
#         self._cam_thread.start()

#     def stop_camera(self):
#         if self._cam_thread:
#             self._cam_thread.stop()
#             self._cam_thread.join(1)
#             self._cam_thread = None

#     @property
#     def camera_ready(self):
#         return self._cam_thread.is_working()

#     def set_context(self, *args, **kwargs):
#         self._cam_thread.set_context(*args, **kwargs)

#     @property
#     def platform_info(self):
#         return self._cam_thread.platform_info

#     @classmethod
#     def save_results(cls, *args, **kwargs):
#         # save_recording(*args, **kwargs)
#         rich.print('[red]TODO: save_results[/red]')

#     def emit_finalize_signal(self):
#         self._finalize_signal.emit()

#     def finalize(self):
#         """Called when finalize signal emitted"""
#         pass


# class BaseModelApp(BaseCameraApp):

#     def __init__(
#             self,
#             *args,
#             model_path=None,
#             inf_kwargs=None,
#             **kwargs):
#         super().__init__(*args, **kwargs)

#         # Find latest calibrated model
#         model_path = model_path or find_latest_calib_model()
#         if not model_path:
#             raise RuntimeError('No available model')

#         # Camera result getters
#         def get_face_result():
#             return self._cam_thread.results.get_face_result()
#         def get_pose_result():  # noqa: E306
#             return self._cam_thread.results.get_pose_result()

#         self._inf_args = (model_path, get_face_result, get_pose_result)
#         self._inf_kwargs = inf_kwargs or {}
#         self._inf_thread = None

#     def start(self):
#         super().start()
#         self.start_inference()

#     def stop(self):
#         self.stop_inference()
#         super().stop()

#     def start_inference(self):
#         rich.print('[red]TODO: start_inference[/red]')
#         # if self._inf_thread:
#         #     raise RuntimeError('Inference thread already instantiated')
#         # self._inf_thread = InferenceThread(*self._inf_args, **self._inf_kwargs)
#         # self._inf_thread.start()

#     def stop_inference(self):
#         rich.print('[red]TODO: stop_inference[/red]')
#         # if self._inf_thread:
#         #     self._inf_thread.stop()
#         #     self._inf_thread.join(1)
#         #     self._inf_thread = None

#     def get_latest_pred(self):
#         rich.print('[red]TODO: get_latest_pred[/red]')
#         # return dict(self._inf_thread.latest_pred)
