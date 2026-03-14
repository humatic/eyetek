import logging
import numpy as np
import os

from eyetek.common import ZmqProcMethod, abspath, np_save
from .addresses import CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR
from .camera import CameraFrameServer, save_camera_list
from .landmarker import LandmarkDataServer
from .messages import CameraUid, CameraFrameHeader, LandmarkResultHeader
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
        assert isinstance(arr, (int, float, np.ndarray))
        self._named_arrs.setdefault(key, []).append(arr)


class OutputRecorder(ZmqProcMethod):

    def __init__(self, *args, out_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.out_path = validate_out_path(out_path, exist_ok=True)
        self._cam_writers = {}
        self._np_writers = {}

    def _get_cam_name(self, cam_uid):
        cam = CameraUid.unpack(cam_uid)
        name = f'camera_{cam.index + cam.backend}'
        return name

    def _get_np_writer(self, cam_uid):
        assert isinstance(cam_uid, bytes)
        writer = self._np_writers.get(cam_uid)
        if not writer:
            name = self._get_cam_name(cam_uid)
            path = os.path.join(self.out_path, f'{name}.npz')
            writer = self.enter_context(NumpyWriter(path))
            self._np_writers[cam_uid] = writer
        return writer

    def _get_cam_writer(self, cam_uid):
        assert isinstance(cam_uid, bytes)
        writer = self._cam_writers.get(cam_uid)
        if not writer:
            name = self._get_cam_name(cam_uid)
            fourcc, ext = ('mp4v', 'mp4')  # smaller files, good quality
            cam_path = os.path.join(self.out_path, f'{name}.{ext}')
            logger.debug('Starting new video writer to %s', cam_path)
            writer = self.enter_context(
                StreamingVideoWriter(cam_path, fourcc=fourcc))
            self._cam_writers[cam_uid] = writer
        return writer

    def run(self, zmq_mgr):

        camera_socket = zmq_mgr.subscribe(CAMERA_PUB_ADDR)
        landmark_socket = zmq_mgr.subscribe(LANDMARK_PUB_ADDR)

        poller = zmq_mgr.get_poller(camera_socket, landmark_socket)

        logger.info('Recording output to: %s', self.out_path)
        os.makedirs(self.out_path, exist_ok=True)

        # Save camera list to JSON file
        save_camera_list(os.path.join(self.out_path, 'cameras.json'))

        with self.new_exit_stack():

            frame_server = self.enter_context(CameraFrameServer())
            landmark_server = self.enter_context(LandmarkDataServer())

            while self.keep_running():

                events = dict(poller.poll(200))

                # TODO: Be wary of the possibility that data is coming in
                # faster than it can be written to file. One symptom might
                # be "timestamp verification" warnings. Another is that the
                # ZMQ sockets might quietly drop frames as their buffers fill.

                if camera_socket in events:
                    cam_uid, header = camera_socket.recv_multipart()
                    header = CameraFrameHeader.unpack(header)
                    frame = frame_server.get_frame(header)
                    cam_writer = self._get_cam_writer(cam_uid)
                    cam_writer.write(frame, header)
                    np_writer = self._get_np_writer(cam_uid)
                    np_writer.append('frame_ts', header.timestamp)

                if landmark_socket in events:
                    cam_uid, header = landmark_socket.recv_multipart()
                    header = LandmarkResultHeader.unpack(header)
                    result = landmark_server.get_result(header, copy=True)
                    if result is not None:
                        np_writer = self._get_np_writer(cam_uid)
                        prefix = header.result_type_label
                        np_writer.append(f'{prefix}_ts', header.timestamp)
                        for i, arr in enumerate(result):
                            np_writer.append(f'{prefix}_{i}', arr)

        logger.debug('Exiting output recorder')
