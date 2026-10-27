import numpy as np
import pytest

from eyetek.common import np_load
from eyetek.plugin import BasePlugin, validate_plugins
from eyetek.recorder import (
    BaseRecordHandler,
    NumpyWriter,
    TargetRecordHandler,
    validate_handlers,
    validate_out_path,
)


def test_validate_out_path(tmp_path):
    root = tmp_path / "out"
    root.mkdir()
    assert validate_out_path(str(root / "new")) == str(root / "new")
    assert validate_out_path(str(root)) == str(root)  # empty dir
    (root / "file").touch()
    with pytest.raises(OSError):
        validate_out_path(str(root))  # no longer empty
    assert validate_out_path(str(root), exist_ok=True)
    with pytest.raises(OSError):
        validate_out_path(str(root / "file"))  # not a directory
    with pytest.raises(OSError):
        validate_out_path(str(root / "missing" / "child"))


def test_numpy_writer_casts_float64(tmp_path):
    path = tmp_path / "out.npz"
    with NumpyWriter(path) as writer:
        writer.append("ts", 1)
        writer.append("ts", 2)
        writer.append("xy", (0.5, 1.5))
        writer.append("xy", (2.5, 3.5))
    data, extra = np_load(path)
    assert extra is None
    np.testing.assert_array_equal(data["ts"], [1, 2])
    assert data["xy"].shape == (2, 2)
    assert data["xy"].dtype == np.float32


def test_validate_handlers():
    assert validate_handlers([TargetRecordHandler]) == [TargetRecordHandler]
    with pytest.raises(TypeError):
        validate_handlers(TargetRecordHandler)
    with pytest.raises(TypeError):
        validate_handlers([object])


def test_record_handler_np_writer_path(tmp_path):
    with BaseRecordHandler(str(tmp_path)) as handler:
        writer = handler.get_np_writer("thing")
        assert handler.get_np_writer("thing") is writer
        writer.append("a", 1)
    assert (tmp_path / "thing.npz").is_file()


class MyPlugin(BasePlugin):
    RECORD_HANDLER = TargetRecordHandler


def test_validate_plugins():
    assert validate_plugins(MyPlugin) == [MyPlugin]
    assert validate_plugins(f"{__name__}.MyPlugin") == [MyPlugin]
    assert validate_plugins([f"{__name__}.MyPlugin"]) == [MyPlugin]
    assert MyPlugin().get_record_handlers() == [TargetRecordHandler]
    assert BasePlugin().get_record_handlers() == []
    with pytest.raises(ImportError):
        validate_plugins("eyetek.plugin.Missing")
    with pytest.raises(TypeError):
        validate_plugins([object])


def test_camera_record_handler_writes_video_and_timestamps(tmp_path):
    from eyetek.camera import ShmCameraBuffer
    from eyetek.event_proxy import CAMERA_FRAME_EVENT
    from eyetek.messages import CameraFrameHeader
    from eyetek.recorder import CameraRecordHandler
    from eyetek.video_writer import count_frames

    cam = "abcdef0123456789"
    timestamps = [1000 + 33 * i for i in range(10)]
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    with ShmCameraBuffer(create=True, size=1 << 20) as shm:
        with CameraRecordHandler(str(tmp_path)) as handler:
            for ts in timestamps:
                i = shm.add_frame(frame, ts)
                header = CameraFrameHeader(cam, ts, shm.name, i, 48, 64, 3)
                handler(CAMERA_FRAME_EVENT, header.pack())
    assert count_frames(str(tmp_path / "camera_abcdef.mp4")) == 10
    data, _ = np_load(tmp_path / "camera_abcdef.npz")
    np.testing.assert_array_equal(data["frame_ts"], timestamps)


def test_record_info_lists_streamed_cameras(tmp_path):
    import json

    from eyetek.camera import CameraInfo
    from eyetek.recorder import OutputRecorder

    camera = CameraInfo(0, "Cam", 200, "V4L2", "/dev/video0", 1, 2, "p", "ab")
    rec = OutputRecorder(out_path=str(tmp_path), cameras=[camera])
    rec._save_record_info(str(tmp_path / "record.json"), "uid")
    info = json.loads((tmp_path / "record.json").read_text())
    assert info["cameras"] == [camera._asdict()]
    assert info["uid"] == "uid"


def test_stream_sample_roundtrip():
    from eyetek.messages import StreamSample

    msg = StreamSample("mote_1", 123, [0.5, -1.0, 2.0])
    assert StreamSample.unpack(msg.pack()) == msg
    with pytest.raises(ValueError):
        StreamSample("bad name!", 1, [])


def test_stream_record_handler(tmp_path):
    from eyetek.event_proxy import STREAM_SAMPLE_EVENT
    from eyetek.messages import StreamSample
    from eyetek.recorder import StreamRecordHandler

    with StreamRecordHandler(str(tmp_path)) as handler:
        for i in range(3):
            msg = StreamSample("imu", 100 + i, [i, 2 * i, 3 * i])
            handler(STREAM_SAMPLE_EVENT, msg.pack())
        # A sample of a different shape is dropped rather than corrupting
        # the file
        handler(STREAM_SAMPLE_EVENT, StreamSample("imu", 200, [1]).pack())
        handler(STREAM_SAMPLE_EVENT, b"not json")
    data, _ = np_load(tmp_path / "stream_imu.npz")
    np.testing.assert_array_equal(data["ts"], [100, 101, 102])
    assert data["values"].shape == (3, 3)
    assert data["ts_recv"].shape == (3,)
