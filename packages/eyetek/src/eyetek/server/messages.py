import struct

from typing import NamedTuple


class CameraUid(NamedTuple):

    index: int
    backend: int

    # camera index (1)
    # backend code (2)
    PACK_FORMAT = '<BH'

    def pack(self):
        return struct.pack(self.PACK_FORMAT, self.index, self.backend)

    @classmethod
    def unpack(cls, buf):
        index, backend = struct.unpack(cls.PACK_FORMAT, buf)
        return cls(index=index, backend=backend)


class CameraFrameHeader(NamedTuple):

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
        buf = struct.pack(
            self.PACK_FORMAT,
            self.buf_idx,
            self.timestamp,
            self.rows,
            self.columns,
            self.channels,
            )
        buf += self.shm_id.encode()
        return buf

    @classmethod
    def unpack(cls, buf):
        buf, shm_id = buf[:17], buf[17:].decode()
        (buf_idx,
         timestamp,
         rows,
         columns,
         channels) = struct.unpack(cls.PACK_FORMAT, buf)
        return cls(
            shm_id=shm_id,
            buf_idx=buf_idx,
            timestamp=timestamp,
            rows=rows,
            columns=columns,
            channels=channels,
            )


class LandmarkResultHeader(NamedTuple):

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
        buf = struct.pack(
            self.PACK_FORMAT,
            self.buf_idx,
            self.timestamp,
            self.size,
            self.result_type,
            )
        buf += self.shm_id.encode()
        return buf

    @classmethod
    def unpack(cls, buf):
        buf, shm_id = buf[:17], buf[17:].decode()
        (buf_idx,
         timestamp,
         size,
         result_type) = struct.unpack(cls.PACK_FORMAT, buf)
        return cls(
            shm_id=shm_id,
            buf_idx=buf_idx,
            timestamp=timestamp,
            size=size,
            result_type=result_type,
            )

    @property
    def result_type_label(self):
        return self.RESULT_TYPE_LABELS[self.result_type]

    @property
    def is_face_result(self):
        return self.result_type == self.RESULT_TYPE_FACE

    @property
    def is_pose_result(self):
        return self.result_type == self.RESULT_TYPE_POSE
