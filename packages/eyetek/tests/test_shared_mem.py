import numpy as np
import pytest

from eyetek.camera import ShmCameraBuffer
from eyetek.common.shared_mem import ShmBuffer, ShmRotatingBuffer


def test_buffer_as_ndarray():
    with ShmBuffer(create=True, size=64) as shm:
        arr = shm.as_ndarray()
        assert arr.dtype == np.uint8
        assert arr.size >= 64
        del arr  # release the export before the buffer closes


def test_unset_buffer_raises():
    shm = ShmBuffer(create=True, size=8)
    with pytest.raises(ValueError):
        shm.name


def test_rotating_append_and_get():
    with ShmRotatingBuffer(create=True, size=64) as shm:
        i = shm.append_data(b"hello", 1)
        assert i == 0
        assert bytes(shm.get_data(i, 5, 1)) == b"hello"


def test_rotating_ident_mismatch_returns_none():
    with ShmRotatingBuffer(create=True, size=64) as shm:
        i = shm.append_data(b"hello", 1)
        assert shm.get_data(i, 5, 2) is None


def test_rotating_wraps_and_overwrites_oldest():
    # The size may be rounded up to whole pages (macOS), so entries are
    # sized from the buffer's actual size: two fit, a third doesn't
    with ShmRotatingBuffer(create=True, size=64) as shm:
        entry = shm.size // 2 - 1  # 8-byte ident + data
        data = bytes(entry - 8)
        assert shm.append_data(data, 1) == 0
        assert shm.append_data(data, 2) == entry
        # Not enough room left for a third entry: wrap to the start
        assert shm.append_data(data, 3) == 0
        assert shm.get_data(0, len(data), 1) is None  # overwritten
        assert bytes(shm.get_data(0, len(data), 3)) == data
        assert bytes(shm.get_data(entry, len(data), 2)) == data


def test_rotating_rejects_oversized_entry():
    with ShmRotatingBuffer(create=True, size=16) as shm:
        with pytest.raises(AssertionError):
            shm.append_data(bytes(shm.size), 1)  # no room for the ident


def test_connect_by_name_shares_memory():
    with ShmRotatingBuffer(create=True, size=64) as owner:
        i = owner.append_data(b"shared", 9)
        with ShmRotatingBuffer(create=False, name=owner.name) as reader:
            assert bytes(reader.get_data(i, 6, 9)) == b"shared"


def test_camera_buffer_frame_roundtrip():
    frame = np.arange(4 * 5 * 3, dtype=np.uint8).reshape(4, 5, 3)
    with ShmCameraBuffer(create=True, size=1024) as shm:
        i = shm.add_frame(frame, 123)
        out = shm.get_frame(i, 123, frame.shape, copy=True)
        np.testing.assert_array_equal(out, frame)
        # A stale timestamp yields an empty frame rather than wrong data
        empty = shm.get_frame(i, 999, frame.shape, copy=True)
        assert not empty.any()
