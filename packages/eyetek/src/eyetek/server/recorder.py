# import cv2 as cv
import logging
import os

# from contextlib import contextmanager

from eyetek.common import ZmqProcMethod, abspath
from .addresses import CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR
from .camera import CameraFrameServer, save_camera_list
from .landmarker import LandmarkDataServer
from .messages import CameraUid, CameraFrameHeader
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


class OutputRecorder(ZmqProcMethod):

    def __init__(self, *args, out_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.out_path = validate_out_path(out_path, exist_ok=True)
        self._cam_writers = {}

    def _get_cam_writer(self, cam_uid, header):
        assert isinstance(cam_uid, bytes)
        writer = self._cam_writers.get(cam_uid)
        if not writer:
            assert isinstance(header, CameraFrameHeader)
            _cam = CameraUid.unpack(cam_uid)
            id_ = _cam.index + _cam.backend
            fourcc, ext = ('mp4v', 'mp4')  # smaller files, good quality
            out_path = os.path.join(self.out_path, f'camera_{id_}.{ext}')
            logger.debug('Starting new video writer to %s', out_path)
            writer = self.enter_context(
                StreamingVideoWriter(out_path, fourcc=fourcc))
            self._cam_writers[cam_uid] = writer
        return writer

    def _write_frame(self, cam_uid, frame, header):
        writer = self._get_cam_writer(cam_uid, header)
        writer.write(frame, header)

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

                if camera_socket in events:
                    cam_uid, header = camera_socket.recv_multipart()
                    header = CameraFrameHeader.unpack(header)
                    frame = frame_server.get_frame(header)
                    self._write_frame(cam_uid, frame, header)

                if landmark_socket in events:
                    cam_uid, header = landmark_socket.recv_multipart()
                    # print('landmark')

        logger.debug('Exiting output recorder')
