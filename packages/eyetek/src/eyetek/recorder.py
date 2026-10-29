import json
import logging
import numpy as np
import os
import rich  # noqa: F401
import uuid

from eyetek.common import (
    ExitStackServer,
    ZmqProcMethod,
    abspath,
    np_save,
    get_now_ms,
    get_now_str,
)
from .camera import CameraFrameServer, list_opencv_cameras
from .data_loader import META_FILE_NAME
from .event_proxy import (
    subscribe_events,
    unpack_event_message,
    CAMERA_FRAME_EVENT,
    FACE_RESULT_EVENT,
    POSE_RESULT_EVENT,
    RAW_POSITION_EVENT,
    POSITION_EVENT,
    STREAM_SAMPLE_EVENT,
    TARGET_EVENT,
)
from .landmarker import LandmarkDataServer
from .messages import (
    CameraFrameHeader,
    LandmarkResultHeader,
    RawPosition,
    FilteredPosition,
    TargetEvent,
)
from .video_writer import StreamingVideoWriter


logger = logging.getLogger(__name__)


def validate_out_path(out_path, exist_ok=False):

    # Normalize path
    path = abspath(out_path)

    # If out path exists, it must be an empty directory
    if os.path.exists(path):
        if not os.path.isdir(path):
            raise OSError(f"Output path must be a directory: {out_path}")
        if os.listdir(path) and not exist_ok:
            raise OSError(f"Output directory must be empty: {out_path}")
    else:
        # Otherwise, parent directory must exist
        parent = os.path.dirname(path)
        if not os.path.isdir(parent):
            raise OSError(f"Parent directory must exist: {parent}")

    return path


def validate_handlers(handlers):

    # TODO: handle case where type->class mapping given explicitly
    if not (
        isinstance(handlers, (list, tuple))
        and all(issubclass(x, BaseRecordHandler) for x in handlers)
    ):
        raise TypeError("List of BaseRecordHandler subclasses expected")

    return list(handlers)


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
        keys = ",".join(sorted(kwargs.keys()))
        logger.debug("Saving numpy data to %s (keys=%s)", self._path, keys)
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
            path = os.path.join(self.out_path, f"{name}.npz")
            writer = self.enter_context(NumpyWriter(path))
            self._np_writers[name] = writer
        return writer


class CameraRecordHandler(BaseRecordHandler):
    EVENT_TYPES = [
        CAMERA_FRAME_EVENT,
        FACE_RESULT_EVENT,
        POSE_RESULT_EVENT,
        RAW_POSITION_EVENT,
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
        name = f"camera_{cam_uid[:6]}"
        return name

    def get_cam_writer(self, cam_uid):
        assert isinstance(cam_uid, str)
        writer = self._cam_writers.get(cam_uid)
        if not writer:
            name = self.get_cam_name(cam_uid)
            cam_path = os.path.join(self.out_path, f"{name}.mp4")
            logger.debug("Starting new video writer to %s", cam_path)
            writer = self.enter_context(StreamingVideoWriter(cam_path))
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
            np_writer.append("frame_ts", msg.timestamp)

        elif isinstance(msg, LandmarkResultHeader):
            result = self.landmark_server.get_result(msg, copy=True)
            if result is not None:
                arr_names = msg.array_names
                assert len(result) == len(arr_names)
                cam_name = self.get_cam_name(msg.camera)
                np_writer = self.get_np_writer(cam_name)
                prefix = msg.result_type_label
                np_writer.append(f"{prefix}_ts", msg.timestamp)
                for arr, name in zip(result, arr_names):
                    np_writer.append(f"{prefix}_{name}", arr)

        elif isinstance(msg, RawPosition):
            cam_name = self.get_cam_name(msg.camera)
            np_writer = self.get_np_writer(cam_name)
            prefix = "raw"
            np_writer.append(f"{prefix}_ts", msg.timestamp)
            for part_str in ("eye_l", "eye_r", "head"):
                part = getattr(msg, part_str)
                part_prefix = f"{prefix}_{part_str}"
                np_writer.append(f"{part_prefix}_screen", part.screen)
                np_writer.append(f"{part_prefix}_pos", part.pos)
                np_writer.append(f"{part_prefix}_ori", part.ori)
                np_writer.append(f"{part_prefix}_rel_ori", part.rel_ori)

        else:
            raise TypeError(f"Unexpected message type: {msg_type}")


class TargetRecordHandler(BaseRecordHandler):
    EVENT_TYPES = [TARGET_EVENT]

    def __call__(self, msg_type, msg):

        # Unpack target message
        msg = unpack_event_message(msg_type, msg)
        if not isinstance(msg, TargetEvent):
            raise TypeError(f"Unexpected message type: {msg_type}")

        # Target data could be coming from another device on the
        # network, potentially with an unsynchronized timestamp.
        # Include a local timestamp for later sync-ing.
        ts_recv = get_now_ms()
        np_writer = self.get_np_writer("targets")
        np_writer.append("target_ts", msg.timestamp)
        np_writer.append("target_origin", msg.origin)
        np_writer.append("target_coord", msg.coord)
        np_writer.append("target_vel", msg.vel)
        np_writer.append("target_ts_recv", ts_recv)


class StreamRecordHandler(BaseRecordHandler):
    """
    Records samples of external data streams, one stream_<name>.npz file
    per stream (source timestamps, receipt timestamps, values).
    """

    EVENT_TYPES = [STREAM_SAMPLE_EVENT]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._lengths = {}  # stream name -> number of values per sample

    def __call__(self, msg_type, msg):
        try:
            msg = unpack_event_message(msg_type, msg)
        except (ValueError, TypeError) as e:
            logger.warning("Dropping invalid stream sample: %s", e)
            return

        # Samples must keep the same shape for the stream to be saved
        n = len(msg.values)
        expected = self._lengths.setdefault(msg.name, n)
        if n != expected:
            logger.warning(
                "Dropping %s sample with %i values (expected %i)",
                msg.name,
                n,
                expected,
            )
            return

        np_writer = self.get_np_writer(f"stream_{msg.name}")
        np_writer.append("ts", msg.timestamp)
        np_writer.append("ts_recv", get_now_ms())
        np_writer.append("values", list(msg.values))


class FilteredPositionRecordHandler(BaseRecordHandler):
    EVENT_TYPES = [POSITION_EVENT]

    def __call__(self, msg_type, msg):

        # Unpack target message
        msg = unpack_event_message(msg_type, msg)
        if not isinstance(msg, FilteredPosition):
            raise TypeError(f"Unexpected message type: {msg_type}")

        np_writer = self.get_np_writer("filtered_positions")
        np_writer.append("pos_ts", msg.timestamp)
        np_writer.append("eye_l_pos", msg.eye_l_pos)
        np_writer.append("eye_l_var", msg.eye_l_var)
        np_writer.append("eye_r_pos", msg.eye_r_pos)
        np_writer.append("eye_r_var", msg.eye_r_var)
        np_writer.append("head_pos", msg.head_pos)
        np_writer.append("head_var", msg.head_var)
        np_writer.append("mixed_pos", msg.mixed_pos)
        np_writer.append("mixed_var", msg.mixed_var)


class OutputRecorder(ZmqProcMethod):
    def __init__(
        self,
        *args,
        out_path=None,
        handlers=None,
        extra=None,
        cameras=None,
        system=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._out_path = validate_out_path(out_path, exist_ok=True)
        self._handlers = validate_handlers(
            [
                CameraRecordHandler,
                TargetRecordHandler,
                FilteredPositionRecordHandler,
                StreamRecordHandler,
            ]
        )
        self._handlers += validate_handlers(handlers or [])
        self._extra = extra

        # Cameras in the stream being recorded (CameraInfo objects). When
        # not given, fall back to every camera connected to the system.
        self._cameras = cameras

        # What's known about the physical setup (see settings.system_info)
        self._system = system

    def _get_cameras(self):
        if self._cameras is None:
            return list_opencv_cameras()
        return list(self._cameras)

    def _save_record_info(self, path, record_uid):
        data = dict(
            uid=record_uid,
            time=get_now_str(),
            time_ms=get_now_ms(),
            cameras=[info._asdict() for info in self._get_cameras()],
            extra=self._extra or None,
            system=self._system,
        )
        with open(path, "w") as f:
            json.dump(data, f, indent=2)

    def _get_handler_event_types(self):
        types = []
        for cls_ in self._handlers:
            types += cls_.get_event_types()
        return sorted(set(types))

    def _init_handlers(self, out_path):
        handlers = {}  # event type -> list of handlers
        for cls_ in self._handlers:
            # Only init a single handler instance, even though
            # it might be used for multiple event types
            h = self.enter_context(cls_(out_path))
            for type_ in cls_.get_event_types():
                handlers.setdefault(type_, []).append(h)
        return handlers

    def run(self, zmq_mgr):

        # Subscribe to events we want to record
        event_types = self._get_handler_event_types()
        socket = subscribe_events(zmq_mgr, filters=event_types)
        logger.debug(
            "Record handlers: %s",
            ", ".join(c.__name__ for c in self._handlers),
        )

        logger.info("Recording output to: %s", self._out_path)
        os.makedirs(self._out_path, exist_ok=True)

        # Save record information as JSON file
        record_uid = uuid.uuid4().hex
        info_path = os.path.join(self._out_path, META_FILE_NAME)
        self._save_record_info(info_path, record_uid)

        with self.new_exit_stack():
            # Init all handlers (core and plugins)
            handlers = self._init_handlers(self._out_path)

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
