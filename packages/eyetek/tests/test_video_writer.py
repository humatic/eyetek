import shutil

import cv2 as cv
import numpy as np
import pytest

from eyetek.messages import CameraFrameHeader
from eyetek.video_writer import StreamingVideoWriter, VideoWriter, count_frames


def test_infer_fourcc():
    assert VideoWriter.infer_fourcc("a.mp4") == "mp4v"
    assert VideoWriter.infer_fourcc("a.avi") == "XVID"
    assert VideoWriter.infer_fourcc("a.mkv") == "FFV1"
    with pytest.raises(ValueError):
        VideoWriter.infer_fourcc("a.gif")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.xfail(
    strict=True,
    reason="the ffmpeg setts rewrite changes pts but not dts, so the MP4 "
    "keeps the initial 30 fps timing",
)
def test_streaming_writer_uses_measured_fps(tmp_path):
    path = str(tmp_path / "out.mp4")
    rng = np.random.default_rng(0)
    n = 30
    with StreamingVideoWriter(path) as writer:
        for i in range(n):
            frame = rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)
            header = CameraFrameHeader(
                "00" * 8, 1000 + 50 * i, "s", 0, 48, 64, 3
            )
            writer.write(frame, header)
        assert writer.estimate_fps() == pytest.approx(20.0)
    assert count_frames(path) == n
    cap = cv.VideoCapture(path)
    try:
        assert cap.get(cv.CAP_PROP_FPS) == pytest.approx(20.0, rel=0.01)
    finally:
        cap.release()
