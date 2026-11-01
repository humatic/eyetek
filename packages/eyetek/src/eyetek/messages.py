import dataclasses
import json
import re
import struct

from dataclasses import dataclass
from enum import IntEnum

from eyetek.common.shared_mem import SHM_NAME_MAX_LEN


CAMERA_UID_BYTES = 8

CAMERA_FMT = "%is" % CAMERA_UID_BYTES
SHM_NAME_FMT = "%ip" % (SHM_NAME_MAX_LEN + 1)


def concat_formats(*args):
    args = [getattr(x, "PACK_FORMAT", x) for x in args]
    assert all(isinstance(x, str) for x in args)
    fmt = ">" + "".join([x.lstrip("@=<>!") for x in args])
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
    PACK_FORMAT = ">%sQ%sIHHB" % (CAMERA_FMT, SHM_NAME_FMT)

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
        args[0] = args[0].hex()  # camera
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
    PACK_FORMAT = ">%sQ%sIIB" % (CAMERA_FMT, SHM_NAME_FMT)

    RESULT_TYPE_FACE = 1
    RESULT_TYPE_POSE = 2
    RESULT_TYPE_LABELS = {
        RESULT_TYPE_FACE: "face",
        RESULT_TYPE_POSE: "pose",
    }

    ARRAY_NAMES = {
        RESULT_TYPE_FACE: ["landmarks", "blendshapes", "transforms"],
        RESULT_TYPE_POSE: ["landmarks", "world_landmarks"],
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
        args[0] = args[0].hex()  # camera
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

    PACK_FORMAT = ">fffffffffff"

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
        "Q",  # timestamp (8)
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
    eye_l_pos: tuple[float, float]
    eye_l_var: tuple[float, float]
    eye_r_pos: tuple[float, float]
    eye_r_var: tuple[float, float]
    head_pos: tuple[float, float]
    head_var: tuple[float, float]
    mixed_pos: tuple[float, float]
    mixed_var: tuple[float, float]

    PACK_FORMAT = ">Qffffffffffffffff"

    def get_pack_args(self):
        return (
            self.timestamp,
            *self.eye_l_pos,
            *self.eye_l_var,
            *self.eye_r_pos,
            *self.eye_r_var,
            *self.head_pos,
            *self.head_var,
            *self.mixed_pos,
            *self.mixed_var,
        )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        return cls(
            args[0],
            args[1:3],
            args[3:5],
            args[5:7],
            args[7:9],
            args[9:11],
            args[11:13],
            args[13:15],
            args[15:],
        )


@dataclass
class RawGesture(BaseMessage):
    camera: str  # hex string
    timestamp: int  # timestamp of underlying signal generation (e.g. camera)
    type: int  # gesture type (see Gesture enum)
    signal: float  # value in [0, 1]
    variance: float  # estimated variance of signal

    # camera (8)
    # timestamp (8)
    # type (1)
    # signal (4)
    # variance (4)
    PACK_FORMAT = ">%sQBff" % CAMERA_FMT

    def get_pack_args(self):
        return (
            bytes.fromhex(self.camera),
            self.timestamp,
            self.type,
            self.signal,
            self.variance,
        )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        assert len(args) == 5
        return cls(args[0].hex(), *args[1:])


@dataclass
class DiscreteGesture(BaseMessage):
    timestamp: int  # timestamp of underlying signal generation (e.g. camera)
    type: int  # gesture type (see Gesture enum)
    state: int  # gesture state (see GestureState enum)

    PACK_FORMAT = ">QBB"


@dataclass
class RawLean(BaseMessage):
    """
    A camera's lean features for one frame, from its pose landmarks, in
    degrees (see body.py): only their change from the resting posture is
    the lean.
    """

    camera: str  # hex string
    timestamp: int
    right: float
    forward: float

    # camera (8)
    # timestamp (8)
    # right (4)
    # forward (4)
    PACK_FORMAT = ">%sQff" % CAMERA_FMT

    def get_pack_args(self):
        return (
            bytes.fromhex(self.camera),
            self.timestamp,
            self.right,
            self.forward,
        )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        return cls(args[0].hex(), *args[1:])


class JoystickType(IntEnum):
    """What drives a joystick."""

    BODY = 0  # leaning (body.py)


@dataclass
class Joystick(BaseMessage):
    """
    A joystick along the screen's axes (x right, y down): its raw angle from
    rest, and its velocity, with its dead zone and sensitivity applied.
    Unitless: clients pick the cursor's speed.
    """

    timestamp: int  # of the frame it was last updated from
    type: int  # what drives it (see JoystickType)
    angle: tuple[float, float]  # degrees from rest
    velocity: tuple[float, float]
    active: bool  # outside the dead zone

    PACK_FORMAT = ">QBffff?"

    def get_pack_args(self):
        return (
            self.timestamp,
            self.type,
            *self.angle,
            *self.velocity,
            self.active,
        )

    @classmethod
    def unpack(cls, buf):
        args = cls._unpack(buf)
        return cls(args[0], args[1], args[2:4], args[4:6], args[6])


@dataclass
class TargetEvent(BaseMessage):
    timestamp: int  # timestamp at original source of signal (e.g. UI)
    origin: tuple[float, float]  # as returned by `get_abs_origin`
    coord: tuple[float, float]
    vel: tuple[float, float]

    # Note: Not including timestamp due to possibility of time discrepencies
    # between devices. Better for server to provide own timestamp upon receipt.

    PACK_FORMAT = ">Qffffff"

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


# Names of external data streams (used in recording file names)
STREAM_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@dataclass
class StreamSample:
    """
    One sample of an external data stream (e.g. a wearable sensor) sent in
    by a client, so that the recorder can save it alongside the camera data.
    Streams vary in shape, so samples are packed as JSON.
    """

    name: str
    timestamp: int  # at the source, in ms
    values: list[float]

    def __post_init__(self):
        if not STREAM_NAME_RE.match(self.name):
            raise ValueError(f"Invalid stream name: {self.name!r}")

    def pack(self):
        return json.dumps(dataclasses.asdict(self)).encode()

    @classmethod
    def unpack(cls, buf):
        return cls(**json.loads(bytes(buf)))


@dataclass
class EngineEvent:
    """
    A server-level event (status change, job progress), as the JSON event
    dict of events.py. Published on the bus so that every consumer receives
    it the same way as the tracking events.
    """

    data: dict

    def pack(self):
        return json.dumps(self.data).encode()

    @classmethod
    def unpack(cls, buf):
        return cls(json.loads(bytes(buf)))
