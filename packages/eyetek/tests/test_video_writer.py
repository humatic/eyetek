import av
import numpy as np
import pytest

from eyetek.messages import CameraFrameHeader
from eyetek.video_writer import StreamingVideoWriter, count_frames, infer_codec


def test_infer_codec():
    assert infer_codec("a.mp4") == "mpeg4"
    assert infer_codec("a.MKV") == "ffv1"
    with pytest.raises(ValueError):
        infer_codec("a.gif")


def write_video(path, timestamps, shape=(48, 64, 3)):
    rng = np.random.default_rng(0)
    with StreamingVideoWriter(path) as writer:
        for ts in timestamps:
            frame = rng.integers(0, 255, shape, dtype=np.uint8)
            header = CameraFrameHeader("00" * 8, ts, "s", 0, *shape)
            writer.write(frame, header)
    return writer


def frame_times(path):
    """Presentation time (s) of each frame in the file."""
    with av.open(str(path)) as container:
        return [float(f.time) for f in container.decode(video=0)]


@pytest.mark.parametrize("ext", ["mp4", "mkv"])
def test_writer_uses_capture_timestamps(tmp_path, ext):
    path = tmp_path / f"out.{ext}"
    timestamps = [1000 + 50 * i for i in range(30)]  # 20 fps
    writer = write_video(path, timestamps)
    assert writer.estimate_fps() == pytest.approx(20.0)
    assert count_frames(str(path)) == 30
    np.testing.assert_allclose(
        frame_times(path), [(t - 1000) / 1000 for t in timestamps], atol=1e-3
    )


def test_writer_keeps_variable_timing(tmp_path):
    path = tmp_path / "out.mp4"
    timestamps = [0, 30, 70, 100, 180, 200]
    write_video(path, timestamps)
    np.testing.assert_allclose(
        frame_times(path), [t / 1000 for t in timestamps], atol=1e-3
    )


def test_writer_drops_out_of_order_frames(tmp_path):
    path = tmp_path / "out.mp4"
    write_video(path, [0, 33, 33, 20, 66])
    assert count_frames(str(path)) == 3


def test_writer_without_frames_writes_nothing(tmp_path):
    path = tmp_path / "out.mp4"
    write_video(path, [])
    assert not path.exists()
