import dataclasses
import struct

from dataclasses import dataclass
# from typing import NamedTuple


def concat_formats(*args):
    args = [getattr(x, 'PACK_FORMAT', x) for x in args]
    assert all(isinstance(x, str) for x in args)
    fmt = '<' + ''.join([x.lstrip('@=<>!') for x in args])
    return fmt


class BaseMessage:

    PACK_FORMAT = None  # subclass must overwrite

    def __iter__(self):
        """
        Make dataclass iterable so it can easily converted to tuple or list.
        See also: `dataclasses.astuple` (creates a deep copy).
        """
        return (getattr(self, f.name) for f in dataclasses.fields(self))

    def _pack(self, *args):
        return struct.pack(self.PACK_FORMAT, *args)

    def pack(self):
        return self._pack(*self)

    @classmethod
    def _unpack(cls, buf):
        return struct.unpack(cls.PACK_FORMAT, buf)

    @classmethod
    def unpack(cls, buf):
        return cls(*cls._unpack(buf))


@dataclass
class CameraUid(BaseMessage):

    index: int
    backend: int

    # camera index (1)
    # backend code (2)
    PACK_FORMAT = '<BH'


@dataclass
class CameraFrameHeader(BaseMessage):

    shm_id: str
    buf_idx: int
    timestamp: int
    rows: int
    columns: int
    channels: int

    # buffer index (4)
    # timestamp (8)
    # rows (2)
    # columns (2)
    # channels (1)
    PACK_FORMAT = '<IQHHB'

    def pack(self):
        buf = self._pack(
            self.buf_idx,
            self.timestamp,
            self.rows,
            self.columns,
            self.channels,
            )
        return buf + self.shm_id.encode()

    @classmethod
    def unpack(cls, buf):
        buf, shm_id = buf[:17], buf[17:].decode()
        args = cls._unpack(buf)
        return cls(shm_id, *args)


@dataclass
class LandmarkResultHeader(BaseMessage):

    shm_id: str
    buf_idx: int
    timestamp: int
    size: int
    result_type: int

    # buffer index (4)
    # timestamp (8)
    # size (4)
    # result type (1)
    PACK_FORMAT = '<IQIB'

    RESULT_TYPE_FACE = 1
    RESULT_TYPE_POSE = 2
    RESULT_TYPE_LABELS = {
        RESULT_TYPE_FACE: 'face',
        RESULT_TYPE_POSE: 'pose',
        }

    def pack(self):
        buf = self._pack(
            self.buf_idx,
            self.timestamp,
            self.size,
            self.result_type,
            )
        return buf + self.shm_id.encode()

    @classmethod
    def unpack(cls, buf):
        buf, shm_id = buf[:17], buf[17:].decode()
        args = cls._unpack(buf)
        return cls(shm_id, *args)

    @property
    def result_type_label(self):
        return self.RESULT_TYPE_LABELS[self.result_type]

    @property
    def is_face_result(self):
        return self.result_type == self.RESULT_TYPE_FACE

    @property
    def is_pose_result(self):
        return self.result_type == self.RESULT_TYPE_POSE


# @dataclass
# class Vec2(BaseMessage):

#     x: float
#     y: float

#     # x (4)
#     # y (4)
#     PACK_FORMAT = '<ff'


# @dataclass
# class Vec3(BaseMessage):

#     x: float
#     y: float
#     z: float

#     # x (4)
#     # y (4)
#     # z (4)
#     PACK_FORMAT = '<fff'


@dataclass
class RawPosition(BaseMessage):

    timestamp: int
    camera: CameraUid
    screen: tuple[float, float]  # 2D
    eyes_pos: tuple[float, float, float]
    eyes_ori: tuple[float, float, float]
    head_pos: tuple[float, float, float]
    head_ori: tuple[float, float, float]
    canon_eyes_ori: tuple[float, float, float]
    canon_head_ori: tuple[float, float, float]

    PACK_FORMAT = concat_formats(
        'Q',        # timestamp (8)
        CameraUid,  # (3)
        'ff',       # (8)
        (6*'fff'),  # (12) each
        )

    def pack(self):
        return self._pack(
            self.timestamp,
            *self.camera,
            *self.screen,
            *self.eyes_pos,
            *self.eyes_ori,
            *self.head_pos,
            *self.head_ori,
            *self.canon_eyes_ori,
            *self.canon_head_ori,
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        assert len(args) == 23
        parts = [
            args[0],      # int
            CameraUid(*args[1:3]),
            args[3:5],    # float tuple
            args[5:8],    # float tuple
            args[8:11],   # float tuple
            args[11:14],  # float tuple
            args[14:17],  # float tuple
            args[17:20],  # float tuple
            args[20:],    # float tuple
            ]
        return cls(*parts)


@dataclass
class FilteredPosition(BaseMessage):

    timestamp: int


@dataclass
class GestureEvent(BaseMessage):

    timestamp: int
