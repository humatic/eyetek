import json
import logging
import numpy as np
import os
import uuid

from eyetek.common import (
    ZmqProcMethod, abspath, np_save, get_now_ms, get_now_str)
from .camera import CameraFrameServer, list_opencv_cameras
from .event_proxy import subscribe_events, unpack_event_message
from .landmarker import LandmarkDataServer
from .messages import CameraFrameHeader, LandmarkResultHeader, TargetEvent
from .video_writer import StreamingVideoWriter


logger = logging.getLogger(__name__)


# TODO: keeping for reference, but remove later
def legacy_save_recording(file_path, results, meta):

    from operator import itemgetter
    from eyetek.sandbox.model.data import unpack_camera_result
    import uuid, time, rich, json  # noqa: E401

    # Sort results
    results = sorted(results.items(), key=itemgetter(0))

    data = []
    blendshape_names = None
    for t, d in results:
        if ('face_result' not in d) or ('target' not in d):
            continue

        result = d['face_result']
        try:
            landmarks, blendshapes, transforms = unpack_camera_result(result)
        except IndexError:
            continue

        if blendshape_names is None:
            blendshape_names = tuple(
                x.category_name for x in result.face_blendshapes[0])

        image_dims = d['face_image_shape'][-2::-1]  # (width, height) pair

        data.append((
            t,
            d['target'],
            d['origin'],
            d['moving'],
            landmarks,
            blendshapes,
            transforms,
            image_dims,
            ))

    # Stack into numpy arrays
    data = [np.stack(arr) for arr in zip(*data)]

    # Convert meta info to JSON to avoid using pickle
    rich.print(meta)
    meta['blendshapes'] = blendshape_names
    meta = json.dumps(meta)

    # Save to a compressed numpy file
    kwargs = {
        'timestamps':  data[0],
        'targets':     data[1],
        'origins':     data[2],
        'moving':      data[3],
        'landmarks':   data[4],
        'blendshapes': data[5],
        'transforms':  data[6],
        'image_dims':  data[7],
        'meta':        meta,
        'uid':         uuid.uuid4().hex,
        'created':     int(time.time() * 1000),
        }
    np.savez_compressed(file_path, **kwargs)
    print(f'Saved results to: {file_path}')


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


class NumpyWriter:

    def __init__(self, path, compress=True):
        self._path = path
        self._compress = compress
        self._named_arrs = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        # Use asarray or stack to join list of data into single ndarray
        kwargs = {k: np.asarray(arr) for k, arr in self._named_arrs.items()}
        keys = ','.join(sorted(kwargs.keys()))
        logger.debug('Saving numpy data to %s (keys=%s)', self._path, keys)
        np_save(self._path, compress=self._compress, **kwargs)

    def append(self, key, arr):
        assert isinstance(key, str)
        assert isinstance(arr, (int, float, tuple, list, np.ndarray))
        self._named_arrs.setdefault(key, []).append(arr)


class OutputRecorder(ZmqProcMethod):

    def __init__(self, *args, out_path=None, extra=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._out_path = validate_out_path(out_path, exist_ok=True)
        self._extra = extra
        self._cam_writers = {}
        self._np_writers = {}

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

    def _get_cam_name(self, cam_uid):
        name = f'camera_{cam_uid[:6]}'
        return name

    def _get_np_writer(self, name):
        assert isinstance(name, str)
        writer = self._np_writers.get(name)
        if not writer:
            path = os.path.join(self._out_path, f'{name}.npz')
            writer = self.enter_context(NumpyWriter(path))
            self._np_writers[name] = writer
        return writer

    def _get_cam_writer(self, cam_uid):
        assert isinstance(cam_uid, str)
        writer = self._cam_writers.get(cam_uid)
        if not writer:
            name = self._get_cam_name(cam_uid)
            fourcc, ext = ('mp4v', 'mp4')  # smaller files, good quality
            cam_path = os.path.join(self._out_path, f'{name}.{ext}')
            logger.debug('Starting new video writer to %s', cam_path)
            writer = self.enter_context(
                StreamingVideoWriter(cam_path, fourcc=fourcc))
            self._cam_writers[cam_uid] = writer
        return writer

    def run(self, zmq_mgr):

        # Subscribe to events we want to record
        socket = subscribe_events(
            zmq_mgr,
            camera_frame=True,
            face_result=True,
            pose_result=True,
            # raw_position=False,
            # raw_gesture=False,
            # position=False,
            # gesture=False,
            # dwell=False,
            target=True,
            )

        logger.info('Recording output to: %s', self._out_path)
        os.makedirs(self._out_path, exist_ok=True)

        # Save record information as JSON file
        record_uid = uuid.uuid4().hex
        info_path = os.path.join(self._out_path, 'record.json')
        self._save_record_info(info_path, record_uid)

        with self.new_exit_stack():

            frame_server = self.enter_context(CameraFrameServer())
            landmark_server = self.enter_context(LandmarkDataServer())

            ready_triggered = False
            while self.keep_running():

                if not socket.poll(200):
                    continue

                # Signal "ready" as soon as first message comes in
                if not ready_triggered:
                    self.trigger_ready_event(strict=False)
                    ready_triggered = True

                msg_type, msg = socket.recv_multipart()
                msg = unpack_event_message(msg_type, msg)

                # TODO: Be wary of the possibility that data is coming in
                # faster than it can be written to file. One symptom might
                # be "timestamp verification" warnings. Another is that the
                # ZMQ sockets might quietly drop frames as their buffers fill.

                if isinstance(msg, CameraFrameHeader):
                    frame = frame_server.get_frame(msg)
                    cam_writer = self._get_cam_writer(msg.camera)
                    cam_writer.write(frame, msg)
                    cam_name = self._get_cam_name(msg.camera)
                    np_writer = self._get_np_writer(cam_name)
                    np_writer.append('frame_ts', msg.timestamp)

                elif isinstance(msg, LandmarkResultHeader):
                    result = landmark_server.get_result(msg, copy=True)
                    if result is not None:
                        arr_names = msg.array_names
                        assert len(result) == len(arr_names)
                        cam_name = self._get_cam_name(msg.camera)
                        np_writer = self._get_np_writer(cam_name)
                        prefix = msg.result_type_label
                        np_writer.append(f'{prefix}_ts', msg.timestamp)
                        for arr, name in zip(result, arr_names):
                            np_writer.append(f'{prefix}_{name}', arr)

                elif isinstance(msg, TargetEvent):

                    # Target data could be coming from another device on the
                    # network, potentially with an unsynchronized timestamp.
                    # Use a locally generated timestamp.
                    # TODO: better way to handle time sync?
                    timestamp = get_now_ms()
                    np_writer = self._get_np_writer('targets')
                    np_writer.append('target_ts', timestamp)
                    np_writer.append('target_origin', msg.origin)
                    np_writer.append('target_coord', msg.coord)
                    np_writer.append('target_vel', msg.vel)
