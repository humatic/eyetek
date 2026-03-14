# import cv2 as cv
import logging
import os

# from contextlib import contextmanager

from eyetek.common import ZmqProcMethod, abspath
from .addresses import CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR
from .camera import CameraFrameServer, VideoWriter, save_camera_list
from .landmarker import LandmarkDataServer
from .messages import CameraUid, CameraFrameHeader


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

        # Min frames required to estimate true fps and rewrite video file
        self._rewrite_thresh = 200
        self._rewritten_cams = set()

    def _get_cam_writer(self, cam_uid, header):
        assert isinstance(cam_uid, bytes)
        writer = self._cam_writers.get(cam_uid)
        if not writer:
            assert isinstance(header, CameraFrameHeader)
            _cam = CameraUid.unpack(cam_uid)
            id_ = _cam.index + _cam.backend
            fourcc, ext = ('FFV1', 'mkv')  # lossless compression
            # fourcc, ext = ('mp4v', 'mp4')  # smaller files, good quality
            out_path = os.path.join(self.out_path, f'camera_{id_}.{ext}')
            logger.debug('Recording camera frames to %s', out_path)
            writer = self.enter_context(VideoWriter(out_path, fourcc=fourcc))
            self._cam_writers[cam_uid] = writer
        return writer

    def _rewrite_video(self, cam_uid):
        writer = self._cam_writers.get(cam_uid)
        if not writer:
            return
        fps = writer.fps
        if writer.num_ts > 2:
            fps = writer.estimate_fps()
        # Switch from lossless to MP4
        out_path = os.path.splitext(writer.out_path)[0] + '.mp4'
        logger.debug('Rewriting video with FPS=%0.2f as %s', fps, out_path)
        writer.rewrite(out_path=out_path, fps=fps)
        self._rewritten_cams.add(cam_uid)

    def _write_frame(self, cam_uid, frame, header):
        writer = self._get_cam_writer(cam_uid, header)
        writer.write(frame, header=header)
        if (
            (cam_uid not in self._rewritten_cams)
            and (writer.num_ts >= self._rewrite_thresh)
        ):
            self._rewrite_video(cam_uid)

    def _rewrite_all(self):
        for cam_uid, writer in self._cam_writers.items():
            if cam_uid not in self._rewritten_cams:
                self._rewrite_video(cam_uid)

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

            # Try to rewrite all video with accurate FPS (if not already)
            self._rewrite_all()

        logger.debug('Exiting output recorder')
