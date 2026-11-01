import pytest
import struct

from hypothesis import given
from hypothesis import strategies as st

from eyetek import event_proxy, messages as m
from eyetek.common.shared_mem import SHM_NAME_MAX_LEN


# Values that survive packing exactly
f32 = st.floats(width=32, allow_nan=False, allow_infinity=False)
u8 = st.integers(0, 2**8 - 1)
u16 = st.integers(0, 2**16 - 1)
u32 = st.integers(0, 2**32 - 1)
u64 = st.integers(0, 2**64 - 1)
camera = st.binary(min_size=8, max_size=8).map(bytes.hex)
shm_name = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789_",
    min_size=1,
    max_size=SHM_NAME_MAX_LEN,
)
xy = st.tuples(f32, f32)
xyz = st.tuples(f32, f32, f32)
part = st.builds(m.RawPositionPart, screen=xy, pos=xyz, ori=xyz, rel_ori=xyz)


def roundtrip(msg):
    return type(msg).unpack(msg.pack())


MESSAGES = [
    st.builds(m.CameraFrameHeader, camera, u64, shm_name, u32, u16, u16, u8),
    st.builds(
        m.LandmarkResultHeader,
        camera,
        u64,
        shm_name,
        u32,
        u32,
        st.sampled_from([1, 2]),
    ),
    st.builds(m.RawPosition, camera, u64, part, part, part),
    st.builds(m.FilteredPosition, u64, *[xy] * 8),
    st.builds(m.RawGesture, camera, u64, u8, f32, f32),
    st.builds(m.DiscreteGesture, u64, u8, u8),
    st.builds(m.TargetEvent, u64, xy, xy, xy),
    st.builds(m.RawLean, camera, u64, f32, f32),
    st.builds(m.Joystick, u64, u8, xy, xy, st.booleans()),
]


@pytest.mark.parametrize(
    "strategy", MESSAGES, ids=lambda s: s.wrapped_strategy.target.__name__
)
@given(data=st.data())
def test_pack_unpack_roundtrip(strategy, data):
    msg = data.draw(strategy)
    assert roundtrip(msg) == msg


def test_pack_sizes_are_stable():
    # The wire format is shared between processes (and, for now, with
    # external consumers). Changing a size is a breaking change.
    sizes = {
        m.CameraFrameHeader: 40,
        m.LandmarkResultHeader: 40,
        m.RawPosition: 148,
        m.FilteredPosition: 72,
        m.RawGesture: 25,
        m.DiscreteGesture: 10,
        m.TargetEvent: 32,
        m.RawLean: 24,
        m.Joystick: 26,
    }
    for cls, size in sizes.items():
        assert struct.calcsize(cls.PACK_FORMAT) == size, cls.__name__


def test_landmark_result_header_labels():
    face = m.LandmarkResultHeader("00" * 8, 1, "shm", 0, 10, 1)
    pose = m.LandmarkResultHeader("00" * 8, 1, "shm", 0, 10, 2)
    assert face.is_face_result and not face.is_pose_result
    assert pose.is_pose_result and not pose.is_face_result
    assert face.result_type_label == "face"
    assert pose.array_names == ["landmarks", "world_landmarks"]


class FakeSocket:
    def __init__(self):
        self.sent = []

    def send_multipart(self, parts):
        self.sent.append(parts)


@pytest.mark.parametrize(
    "msg, msg_type",
    [
        (m.FilteredPosition(5, *[(1.0, 2.0)] * 8), event_proxy.POSITION_EVENT),
        (m.DiscreteGesture(5, 3, 1), event_proxy.GESTURE_EVENT),
        (
            m.RawGesture("00" * 8, 5, 3, 0.5, 0.0),
            event_proxy.RAW_GESTURE_EVENT,
        ),
        (m.RawLean("00" * 8, 5, 1.0, -2.0), event_proxy.RAW_LEAN_EVENT),
        (
            m.Joystick(5, m.JoystickType.BODY, (4.0, 1.0), (0.5, 0.0), True),
            event_proxy.JOYSTICK_EVENT,
        ),
    ],
)
def test_send_and_unpack_event(msg, msg_type):
    sock = FakeSocket()
    event_proxy.send_event(sock, msg)
    [(sent_type, payload)] = sock.sent
    assert sent_type == msg_type
    assert event_proxy.unpack_event_message(sent_type, payload) == msg


def test_send_target_event():
    sock = FakeSocket()
    event_proxy.send_target_event(
        sock, timestamp=7, origin=(1, 2), coord=(3, 4), vel=(0, 0)
    )
    [(sent_type, payload)] = sock.sent
    assert sent_type == event_proxy.TARGET_EVENT
    msg = event_proxy.unpack_event_message(sent_type, payload)
    assert msg == m.TargetEvent(7, (1, 2), (3, 4), (0, 0))
