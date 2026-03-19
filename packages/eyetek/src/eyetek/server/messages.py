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

    camera: CameraUid
    timestamp: int
    eye_l: RawPositionPart
    eye_r: RawPositionPart
    head: RawPositionPart

    PACK_FORMAT = concat_formats(
        CameraUid,
        'Q',  # timestamp (8)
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
            *self.camera,
            self.timestamp,
            *self.eye_l.get_pack_args(),
            *self.eye_r.get_pack_args(),
            *self.head.get_pack_args(),
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        assert len(args) == 36
        parts = [
            CameraUid(*args[:2]),
            args[2],  # timestamp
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

    # TODO: work needed to merge raw gestures from multiple cameras into one

    camera: CameraUid
    timestamp: int  # timestamp of underlying signal generation (e.g. camera)
    uid: int        # timestamp that uniquely identifies a single gesture event
    type: int       # gesture type (see gestures.Gesture)

    # CameraUid (3)
    # timestamp (8)
    # uid (8)
    # type (2)
    PACK_FORMAT = concat_formats(CameraUid, 'QQH')

    def get_pack_args(self):
        assert isinstance(self.camera, CameraUid)
        return (
            *self.camera,
            self.timestamp,
            self.uid,
            self.type,
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        assert len(args) == 5
        return cls(CameraUid(*args[:2]), *args[2:])


@dataclass
class FilteredGesture(BaseMessage):

    pass  # TODO


@dataclass
class DwellEvent(BaseMessage):

    timestamp: int  # timestamp of underlying signal generation (e.g. camera)
    uid: int        # timestamp that uniquely identifies a single dwell event
    coord: tuple[float, float]
    error: float
    act: float
    n: int

    # timestamp (8)
    # uid (8)
    # x (4)
    # y (4)
    # error (4)
    # act (4)
    # n (4)
    PACK_FORMAT = '<QQffffL'

    def get_pack_args(self):
        return (
            self.timestamp,
            self.uid,
            *self.coord,
            self.error,
            self.act,
            self.n,
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        return cls(*args[:2], args[2:4], *args[4:])
