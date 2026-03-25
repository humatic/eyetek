import multiprocessing as mp
import platform
# import queue
import rich
import time
import uuid

from PySide6.QtCore import QObject, Signal

from eyetek.common import MultiprocMixin
from eyetek.server.messages import FilteredPosition
from ..signal_bridge import SignalBridgeMixin, SignalBridgeLoop
from ..utils import find_latest_calib_model, get_screen_params


def get_platform_info(camera):
    info = platform.uname()._asdict()
    info['node_id'] = hex(uuid.getnode())  # hardware address
    info['camera_id'] = str(camera.index)
    info['camera_name'] = str(camera.name or camera.index)
    info['camera_backend'] = str(camera.backend_name)

    # TODO: include human-readable camera description using Qt
    # See: utils.list_camera_names
    info['id'] = ' '.join(info[k] for k in [
        'node', 'system', 'machine', 'processor',
        'camera_backend', 'camera_name'])
    return info


class BaseApp(MultiprocMixin, SignalBridgeMixin, QObject):

    _finalize_signal = Signal()

    def __init__(
            self,
            main_window,
            *args,
            fullscreen=False,
            model_path=None,
            camera=None,
            cam_kwargs=None,
            inf_kwargs=None,
            **kwargs):

        super().__init__(*args, stop_event=mp.Event(), **kwargs)

        self.main_window = main_window
        self.fullscreen = fullscreen
        self.screen_params = None

        # Find latest calibrated model
        model_path = model_path or find_latest_calib_model()
        if not model_path:
            raise RuntimeError('No available model')
        self._model_path = model_path

        self._is_inferencing = False
        self._pos_recency = 0
        self._max_recency = 3
        self._latest_pred = {}

        self._finalize_signal.connect(self.finalize)
        # self._finalize_signal.connect(self.finalize, Qt.QueuedConnection)

        # TODO: remove/replace
        rich.print('[red]camera[/red]', camera)
        rich.print('[red]cam_kwargs[/red]', cam_kwargs)
        rich.print('[red]inf_kwargs[/red]', inf_kwargs)

    @property
    def results(self):
        rich.print('[red]BaseApp.results[/red]')

    @property
    def server_mgr(self):
        return self.main_window.server_mgr

    def start(self):
        self.screen_params = get_screen_params()
        self.start_exit_stack()
        self.start_thread(
            SignalBridgeLoop,
            bridge=self.bridge,
            subscribe=dict(  # subscribe to all position and gesture events
                raw_position=True,
                raw_gesture=True,
                position=True,
                gesture=True,
                dwell=True,
                ),
            )
        self.server_mgr.start_stream(model_path=self._model_path)
        self.add_finalizer(self.server_mgr.cleanup)

    def stop(self):
        self.trigger_stop_event()
        self.stop_exit_stack()

    def get_latest_pred(self):
        return dict(self._latest_pred)

    def on_new_event(self, msg_type, msg):
        self._is_inferencing = True

        now = time.perf_counter()

        if isinstance(msg, FilteredPosition):

            # Track latest valid data time
            self._pos_recency = now

            rich.print(msg.coord)

            # Save predictions
            self._latest_pred.update(
                eyes=msg.coord,
                # head=msg.coord,  # TODO
                # face_gest=gestures,
                # eyes_dwell=eyes_dwell,
                )

        elif now - self._pos_recency > self._max_recency:
            # Clear positions if now stale
            self._latest_pred.update(
                eyes=None,
                # head=None,  # TODO
                # face_gest=None,
                # eyes_dwell=None,
                )

        # # Extract screen positions of eyes and head
        # screen = output['screen'].cpu().numpy()
        # eyes = screen[:, :2].mean(1)
        # head = screen[:, 2]

        # # Track dwell activation
        # if self._reset_dwell:
        #     try:
        #         # print('Resetting!!!!')
        #         self._dwell_filter.reset()
        #     except AttributeError:
        #         pass
        #     self._reset_dwell = False
        # eyes_dwell = self._dwell_filter(eyes)

        # # Apply optional location smoothing
        # eyes = self._smooth_eyes(eyes)
        # head = self._smooth_head(head)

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
        return self._is_inferencing

    def set_context(self, *args, **kwargs):
        # self._cam_thread.set_context(*args, **kwargs)
        rich.print('[red]TODO: set_context[/red]')

    @property
    def platform_info(self):
        # return get_platform_info(camera)
        rich.print('[red]TODO: set_context[/red]')
        return {}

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

#     def get_time_ms(self):
#         return get_time_ms()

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
