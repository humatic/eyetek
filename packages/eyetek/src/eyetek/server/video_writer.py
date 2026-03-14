import cv2 as cv
import logging
import numpy as np
import os
# import rich

from tempfile import TemporaryDirectory

from .messages import CameraFrameHeader


logger = logging.getLogger(__name__)


def get_cv_video_writer(path, fps, width, height, fourcc):
    fourcc = cv.VideoWriter_fourcc(*fourcc)
    return cv.VideoWriter(path, fourcc, fps, (width, height))


def rewrite_video(src_path, writer):
    assert isinstance(src_path, str)
    assert isinstance(writer, cv.VideoWriter)
    cap = cv.VideoCapture(src_path)
    try:
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
            writer.write(frame)
    finally:
        cap.release()


class VideoWriter:

    def __init__(
            self,
            out_path,
            width=None,
            height=None,
            fps=None,
            fourcc=None,
            ):
        self._out_path = out_path
        self._width = width    # can be inferred later
        self._height = height  # can be inferred later
        self._fps = fps or 30  # note: actual FPS may be unknown at write time
        self._fourcc = fourcc or self.infer_fourcc(self._out_path)
        self._writer = None

    @property
    def out_path(self):
        return self._out_path

    @property
    def fps(self):
        return self._fps

    def __enter__(self):
        # VideoWriter lazy loaded
        return self

    def __exit__(self, *args):
        if self._writer:
            self._writer.release()

    @classmethod
    def infer_fourcc(cls, out_path):
        if out_path.endswith('.avi'):
            fourcc = 'XVID'
        elif out_path.endswith('.mp4'):
            fourcc = 'mp4v'
        elif out_path.endswith('.mkv'):
            # Let's choose to make *.mkv our lossless file format
            fourcc = 'FFV1'
        else:
            raise ValueError('Unabled to infer fourcc string')
        return fourcc

    def _init_writer(self):
        """Return new VideoWriter using class members."""
        return get_cv_video_writer(
            self._out_path, self._fps, self._width, self._height, self._fourcc)

    def write(self, frame):
        if not self._writer:
            self._width = self._width or frame.shape[1]
            self._height = self._height or frame.shape[0]
            self._writer = self._init_writer()
        self._writer.write(frame)


class StreamingVideoWriter(VideoWriter):

    """
    Two unfortunate aspects of OpenCV necessitate extra logic on our part to
    stream camera frames directly to video file. First, the FPS reported by
    `cap.get(cv.CAP_PROP_FPS)` can be totally wrong. Second, the FPS used
    by `VideoCapture` can only be set once, at initialization. Thus, if we
    want accurate FPS, we must rewrite the video on-the-fly once we have an
    accurate estimate of what the true FPS is.
    """

    def __init__(self, *args, rewrite_thresh=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._ts_arr = []
        self._tmp_dir = None

        # Min frames required to estimate true fps and auto-rewrite video file
        self._rewrite_thresh = rewrite_thresh or 200
        self._rewritten = False

    def __enter__(self):
        self._tmp_dir = TemporaryDirectory()
        return super().__enter__()

    def __exit__(self, *args):
        if self._is_rewritable():
            self._rewrite()
        super().__exit__(*args)
        self._tmp_dir.cleanup()
        self._tmp_dir = None

    def estimate_fps(self):
        if len(self._ts_arr) < 2:
            raise RuntimeError('Two or more timesteps required')
        # Find mean of time deltas between frames (in ms).
        # Note: Using median instead of mean to remove outliers might seem
        # intuitive, but it will also likely cause the total length of the
        # video to be off. This matters most when recording synchronous
        # videos that are intended to line up (e.g. for later editing).
        td = np.mean(np.diff(self._ts_arr))
        return 1000 / td  # frames per second

    def _get_tmp_video_path(self):
        if not self._tmp_dir:
            raise RuntimeError('Temporary directory not ready')
        return os.path.join(self._tmp_dir.name, 'video.mkv')

    def _is_rewritable(self):
        return (not self._rewritten) and os.path.isfile(self._get_tmp_video_path())  # noqa: E501

    def _init_writer(self, default=False):
        assert self._width and self._height and self._fps
        if default:
            return super()._init_writer()
        else:
            # This is the first time writing to file where we don't know the
            # true FPS yet. So write to a temp file using a lossless format.
            fourcc = 'FFV1'
            path = self._get_tmp_video_path()
            logger.debug('Temporary video for initial streaming: %s', path)
            return get_cv_video_writer(
                path, self._fps, self._width, self._height, fourcc)

    def write(self, frame, header):

        # Write frame using default mechanics. The first time this is called
        # it will create a lossless writer directed to a temp file.
        super().write(frame)

        # Track timestamp for FPS estimation
        if isinstance(header, bytes):
            header = CameraFrameHeader.unpack(header)
        self._ts_arr.append(header.timestamp)
        # print('true FPS:', self.estimate_fps())

        # Auto-rewrite if minimum requirements met
        if self._is_rewritable() and len(self._ts_arr) >= self._rewrite_thresh:
            self._rewrite()

    def _rewrite(self):

        # Use lossless temporary video as source
        tmp_path = self._get_tmp_video_path()
        assert os.path.isfile(tmp_path)

        # Estimate a better FPS
        if len(self._ts_arr) >= 2:
            self._fps = self.estimate_fps()

        # Replace temporary writer with the default writer
        if self._writer:
            self._writer.release()
        self._writer = self._init_writer(default=True)

        # Rewrite old video using new settings
        logger.debug(
            'Rewriting streamed video file "%s" with FPS=%0.2f',
            os.path.basename(self._out_path), self._fps)
        rewrite_video(tmp_path, self._writer)
        self._rewritten = True

        # Delete temp file
        os.remove(tmp_path)
