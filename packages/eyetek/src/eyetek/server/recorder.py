import json
import logging
import numpy as np
import os
import uuid

from eyetek.common import (
    ExitStackServer, ZmqProcMethod, abspath, np_save, get_now_ms, get_now_str)
from .camera import CameraFrameServer, list_opencv_cameras
from .data_loader import META_FILE_NAME
from .event_proxy import (
    subscribe_events,
    unpack_event_message,
    CAMERA_FRAME_EVENT,
    FACE_RESULT_EVENT,
    POSE_RESULT_EVENT,
    TARGET_EVENT,
    )
from .landmarker import LandmarkDataServer
from .messages import CameraFrameHeader, LandmarkResultHeader, TargetEvent
from .video_writer import StreamingVideoWriter


logger = logging.getLogger(__name__)


def validate_out_path(out_path, exist_ok=False):

    # Normalize path
    path = abspath(out_path)

    # If out path exists, it must be an empty directory
    if os.path.exists(path):
        if not os.path.isdir(path):
            raise OSError(f'Output path must be a directory: {out_path}')
        if os.listdir(path) and not exist_ok:
            raise OSError(f'Output directory must be empty: {out_path}')
    else:
        # Otherwise, parent directory must exist
        parent = os.path.dirname(path)
        if not os.path.isdir(parent):
            raise OSError(f'Parent directory must exist: {parent}')

    return out_path


def validate_handlers(handlers):

    # TODO: handle case where type->class mapping given explicitly
    if not (
        isinstance(handlers, (list, tuple)) and
        all(issubclass(x, BaseRecordHandler) for x in handlers)
    ):
        raise TypeError('List of BaseRecordHandler subclasses expected')

    valid = []
    for cls_ in handlers:
        types = cls_.get_event_types()
        for type_ in types:
            valid.append((type_, cls_))

    return valid


class NumpyWriter:

    def __init__(self, path, compress=True, auto_float32=True):
        self._path = path
        self._compress = compress
        self._named_arrs = {}
        self._auto_float32 = auto_float32

    def __enter__(self):
        return self

    def __exit__(self, *args):
        # Use asarray or stack to join list of data into single ndarray
        kwargs = {k: np.asarray(arr) for k, arr in self._named_arrs.items()}
        kwargs = self._auto_cast(**kwargs)
        keys = ','.join(sorted(kwargs.keys()))
        logger.debug('Saving numpy data to %s (keys=%s)', self._path, keys)
        np_save(self._path, compress=self._compress, **kwargs)

    def _auto_cast(self, **kwargs):
        if self._auto_float32:
            # Auto-cast float64 to float32
            for k, arr in list(kwargs.items()):
                if arr.dtype == np.float64:
                    kwargs[k] = arr.astype(np.float32)
        return kwargs

    def append(self, key, arr):
        assert isinstance(key, str)
        assert isinstance(arr, (int, float, tuple, list, np.ndarray))
        self._named_arrs.setdefault(key, []).append(arr)


class BaseRecordHandler(ExitStackServer):

    EVENT_TYPES = []

    @classmethod
    def get_event_types(cls):
        return list(cls.EVENT_TYPES)

    def __init__(self, out_path, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.out_path = out_path
        self._np_writers = {}

    def __call__(self, msg_type, *args):
        raise NotImplementedError

    def get_np_writer(self, name):
        assert isinstance(name, str)
        writer = self._np_writers.get(name)
        if not writer:
            path = os.path.join(self.out_path, f'{name}.npz')
            writer = self.enter_context(NumpyWriter(path))
            self._np_writers[name] = writer
        return writer


class CameraRecordHandler(BaseRecordHandler):

    EVENT_TYPES = [
        CAMERA_FRAME_EVENT,
        FACE_RESULT_EVENT,
        POSE_RESULT_EVENT,
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._cam_writers = {}
        self._frame_server = None
        self._landmark_server = None

    @property
    def frame_server(self):
        if self._frame_server is None:
            self._frame_server = self.enter_context(CameraFrameServer())
        return self._frame_server

    @property
    def landmark_server(self):
        if self._landmark_server is None:
            self._landmark_server = self.enter_context(LandmarkDataServer())
        return self._landmark_server

    def get_cam_name(self, cam_uid):
        name = f'camera_{cam_uid[:6]}'
        return name

    def get_cam_writer(self, cam_uid):
        assert isinstance(cam_uid, str)
        writer = self._cam_writers.get(cam_uid)
        if not writer:
            name = self.get_cam_name(cam_uid)
            fourcc, ext = ('mp4v', 'mp4')  # smaller files, good quality
            cam_path = os.path.join(self.out_path, f'{name}.{ext}')
            logger.debug('Starting new video writer to %s', cam_path)
            writer = self.enter_context(
                StreamingVideoWriter(cam_path, fourcc=fourcc))
            self._cam_writers[cam_uid] = writer
        return writer

    def __call__(self, msg_type, msg):
        msg = unpack_event_message(msg_type, msg)

        # TODO: Be wary of the possibility that data is coming in
        # faster than it can be written to file. One symptom might
        # be "timestamp verification" warnings. Another is that the
        # ZMQ sockets might quietly drop frames as their buffers fill.

        if isinstance(msg, CameraFrameHeader):
            frame = self.frame_server.get_frame(msg)
            cam_writer = self.get_cam_writer(msg.camera)
            cam_writer.write(frame, msg)
            cam_name = self.get_cam_name(msg.camera)
            np_writer = self.get_np_writer(cam_name)
            np_writer.append('frame_ts', msg.timestamp)

        elif isinstance(msg, LandmarkResultHeader):
            result = self.landmark_server.get_result(msg, copy=True)
            if result is not None:
                arr_names = msg.array_names
                assert len(result) == len(arr_names)
                cam_name = self.get_cam_name(msg.camera)
                np_writer = self.get_np_writer(cam_name)
                prefix = msg.result_type_label
                np_writer.append(f'{prefix}_ts', msg.timestamp)
                for arr, name in zip(result, arr_names):
                    np_writer.append(f'{prefix}_{name}', arr)

        else:
            raise TypeError(f'Unexpected message type: {msg_type}')


class TargetRecordHandler(BaseRecordHandler):

    EVENT_TYPES = [TARGET_EVENT]

    def __call__(self, msg_type, msg):

        # Unpack target message
        msg = unpack_event_message(msg_type, msg)
        if not isinstance(msg, TargetEvent):
            raise TypeError(f'Unexpected message type: {msg_type}')

        # Target data could be coming from another device on the
        # network, potentially with an unsynchronized timestamp.
        # Include a local timestamp for later sync-ing.
        ts_recv = get_now_ms()
        np_writer = self.get_np_writer('targets')
        np_writer.append('target_ts', msg.timestamp)
        np_writer.append('target_origin', msg.origin)
        np_writer.append('target_coord', msg.coord)
        np_writer.append('target_vel', msg.vel)
        np_writer.append('target_ts_recv', ts_recv)


class OutputRecorder(ZmqProcMethod):

    def __init__(self, *args, out_path=None, handlers=None, extra=None, **kwargs):  # noqa: E501
        super().__init__(*args, **kwargs)
        self._out_path = validate_out_path(out_path, exist_ok=True)
        self._handlers = validate_handlers([
            CameraRecordHandler,
            TargetRecordHandler,
            ])
        self._handlers += validate_handlers(handlers or [])
        self._extra = extra

    def _save_record_info(self, path, record_uid):
        data = dict(
            uid=record_uid,
            time=get_now_str(),
            time_ms=get_now_ms(),
            cameras=[info._asdict() for info in list_opencv_cameras()],
            extra=self._extra or None,
            )
        with open(path, 'w') as f:
            json.dump(data, f, indent=2)

    def run(self, zmq_mgr):

        # Subscribe to events we want to record
        event_types, handler_classes = zip(*self._handlers)
        event_types = set(event_types)
        handler_classes = set(handler_classes)
        socket = subscribe_events(zmq_mgr, filters=event_types)
        logger.debug(
            'Record handlers: %s',
            ', '.join(c.__name__ for c in handler_classes))

        logger.info('Recording output to: %s', self._out_path)
        os.makedirs(self._out_path, exist_ok=True)

        # Save record information as JSON file
        record_uid = uuid.uuid4().hex
        info_path = os.path.join(self._out_path, META_FILE_NAME)
        self._save_record_info(info_path, record_uid)

        with self.new_exit_stack():

            # Init all handlers (core and plugins)
            handlers = {type_: [] for type_ in event_types}
            for type_, cls_ in self._handlers:
                handlers[type_].append(
                    self.enter_context(cls_(self._out_path)))

            # Enter event loop
            ready_triggered = False
            while self.keep_running():

                if not socket.poll(200):
                    continue

                # Signal "ready" as soon as first message comes in
                if not ready_triggered:
                    self.trigger_ready_event(strict=False)
                    ready_triggered = True

                parts = socket.recv_multipart()
                msg_type = parts[0]
                for h in handlers[msg_type]:
                    h(*parts)
