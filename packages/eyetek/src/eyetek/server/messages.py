import dataclasses
import struct

from dataclasses import dataclass

from eyetek.common.shared_mem import SHM_NAME_MAX_LEN


CAMERA_UID_BYTES = 8

CAMERA_FMT = '%is' % CAMERA_UID_BYTES
SHM_NAME_FMT = '%ip' % (SHM_NAME_MAX_LEN + 1)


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
class CameraFrameHeader(BaseMessage):

    camera: str  # hex string
    timestamp: int
    shm_name: str
    buf_idx: int
    rows: int
    columns: int
    channels: int

    # camera (8)
    # timestamp (8)
    # shared memory name (15)
    # buffer index (4)
    # rows (2)
    # columns (2)
    # channels (1)
    PACK_FORMAT = '<%sQ%sIHHB' % (CAMERA_FMT, SHM_NAME_FMT)

    def get_pack_args(self):
        return (
            bytes.fromhex(self.camera),
            self.timestamp,
            self.shm_name.encode(),
            self.buf_idx,
            self.rows,
            self.columns,
            self.channels,
            )

    @classmethod
    def unpack(cls, buf):
        args = list(cls._unpack(buf))
        args[0] = args[0].hex()     # camera
        args[2] = args[2].decode()  # shm_name
        return cls(*args)


@dataclass
class LandmarkResultHeader(BaseMessage):

    camera: str  # hex string
    timestamp: int
    shm_name: str
    buf_idx: int
    size: int
    result_type: int

    # camera (8)
    # timestamp (8)
    # shared memory name (15)
    # buffer index (4)
    # size (4)
    # result type (1)
    PACK_FORMAT = '<%sQ%sIIB' % (CAMERA_FMT, SHM_NAME_FMT)

    RESULT_TYPE_FACE = 1
    RESULT_TYPE_POSE = 2
    RESULT_TYPE_LABELS = {
        RESULT_TYPE_FACE: 'face',
        RESULT_TYPE_POSE: 'pose',
        }

    ARRAY_NAMES = {
        RESULT_TYPE_FACE: ['landmarks', 'blendshapes', 'transforms'],
        RESULT_TYPE_POSE: ['landmarks', 'world_landmarks'],
        }

    def get_pack_args(self):
        return (
            bytes.fromhex(self.camera),
            self.timestamp,
            self.shm_name.encode(),
            self.buf_idx,
            self.size,
            self.result_type,
            )

    @classmethod
    def unpack(cls, buf):
        args = list(cls._unpack(buf))
        args[0] = args[0].hex()     # camera
        args[2] = args[2].decode()  # shm_name
        return cls(*args)

    @property
    def result_type_label(self):
        return self.RESULT_TYPE_LABELS[self.result_type]

    @property
    def is_face_result(self):
        return self.result_type == self.RESULT_TYPE_FACE

    @property
    def is_pose_result(self):
        return self.result_type == self.RESULT_TYPE_POSE

    @property
    def array_names(self):
        return self.ARRAY_NAMES[self.result_type]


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

    camera: str  # hex string
    timestamp: int
    eye_l: RawPositionPart
    eye_r: RawPositionPart
    head: RawPositionPart

    PACK_FORMAT = concat_formats(
        CAMERA_FMT,
        'Q',  # timestamp (8)
        RawPositionPart,
        RawPositionPart,
        RawPositionPart,
        )

    def get_pack_args(self):
        assert isinstance(self.eye_l, RawPositionPart)
        assert isinstance(self.eye_r, RawPositionPart)
        assert isinstance(self.head, RawPositionPart)
        return (
            bytes.fromhex(self.camera),
            self.timestamp,
            *self.eye_l.get_pack_args(),
            *self.eye_r.get_pack_args(),
            *self.head.get_pack_args(),
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        assert len(args) == 35
        parts = [
            args[0].hex(),  # camera
            args[1],  # timestamp
            RawPositionPart.unpack(args[2:13]),
            RawPositionPart.unpack(args[13:24]),
            RawPositionPart.unpack(args[24:]),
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

    camera: str     # hex string
    timestamp: int  # timestamp of underlying signal generation (e.g. camera)
    uid: int        # timestamp that uniquely identifies a single gesture event
    type: int       # gesture type (see gestures.Gesture)

    # camera (8)
    # timestamp (8)
    # uid (8)
    # type (2)
    PACK_FORMAT = '<%sQQH' % CAMERA_FMT

    def get_pack_args(self):
        return (
            bytes.fromhex(self.camera),
            self.timestamp,
            self.uid,
            self.type,
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        assert len(args) == 4
        return cls(args[0].hex(), *args[1:])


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


@dataclass
class TargetEvent(BaseMessage):

    timestamp: int  # timestamp at original source of signal (e.g. UI)
    origin: tuple[float, float]  # as returned by `get_abs_origin`
    coord: tuple[float, float]
    vel: tuple[float, float]

    # Note: Not including timestamp due to possibility of time discrepencies
    # between devices. Better for server to provide own timestamp upon receipt.

    PACK_FORMAT = '<Qffffff'

    def get_pack_args(self):
        return (
            self.timestamp,
            *self.origin,
            *self.coord,
            *self.vel,
            )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        return cls(args[0], args[1:3], args[3:5], args[5:])
