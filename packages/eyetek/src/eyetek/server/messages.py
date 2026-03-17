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

    def get_pack_args(self):
        return tuple(self)

    def pack(self):
        return self._pack(*self.get_pack_args())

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


@dataclass
class RawPositionPart(BaseMessage):

    screen: tuple[float, float]
    pos: tuple[float, float, float]
    ori: tuple[float, float, float]
    rel_ori: tuple[float, float, float]

    PACK_FORMAT = '<fffffffffff'

    _COUNT = 11

    def get_pack_args(self):
        args = (
            *self.screen,
            *self.pos,
            *self.ori,
            *self.rel_ori,
            )
        assert len(args) == self._COUNT
        return args

    @classmethod
    def unpack(cls, buf):
        # If buf is not bytes, assume that it's already unpacked
        args = cls._unpack(buf) if isinstance(buf, bytes) else buf
        assert len(args) == cls._COUNT
        return cls(
            args[:2],
            args[2:5],
            args[5:8],
            args[8:],
            )


@dataclass
class RawPosition(BaseMessage):

    timestamp: int
    camera: CameraUid
    eye_l: RawPositionPart
    eye_r: RawPositionPart
    head: RawPositionPart

    PACK_FORMAT = concat_formats(
        'Q',  # timestamp (8)
        CameraUid,
        RawPositionPart,
        RawPositionPart,
        RawPositionPart,
        )

    def get_pack_args(self):
        assert isinstance(self.camera, CameraUid)
        assert isinstance(self.eye_l, RawPositionPart)
        assert isinstance(self.eye_r, RawPositionPart)
        assert isinstance(self.head, RawPositionPart)
        return (
            self.timestamp,
            *self.camera,
            *self.eye_l.get_pack_args(),
            *self.eye_r.get_pack_args(),
            *self.head.get_pack_args(),
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        assert len(args) == 23
        parts = [
            args[0],  # timestamp
            CameraUid(*args[1:3]),
            RawPositionPart.unpack(args[3:14]),
            RawPositionPart.unpack(args[14:25]),
            RawPositionPart.unpack(args[25:]),
            ]
        return cls(*parts)


@dataclass
class FilteredPosition(BaseMessage):

    timestamp: int
    coord: tuple[float, float]

    # timestamp (8)
    # x (4)
    # y (4)
    PACK_FORMAT = '<Qff'

    def get_pack_args(self):
        return (self.timestamp, *self.coord)

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        return cls(args[0], args[1:])


@dataclass
class RawGesture(BaseMessage):

    timestamp: int


@dataclass
class FilteredGesture(BaseMessage):

    type: int       # gesture type (see gestures.Gesture)
    id: int         # timestamp that uniquely identifies a single gesture event
    timestamp: int  # timestamp of underlying signal generation (e.g. camera)

    # type (2)
    # id (8)
    # timestamp (8)
    PACK_FORMAT = '<HQQ'
