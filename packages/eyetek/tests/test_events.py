import json

import pytest

from eyetek import event_proxy as ep
from eyetek import messages as m
from eyetek.events import (
    EVENT_TYPES,
    GestureEvent,
    JoystickEvent,
    PositionEvent,
    RawGestureEvent,
    RawPositionEvent,
    StreamSampleEvent,
    TargetEventModel,
    bus_to_event,
)


PART = m.RawPositionPart((1, 2), (3, 4, 5), (0, 0, 1), (0, 0, 1))

CASES = [
    (
        ep.POSITION_EVENT,
        m.FilteredPosition(5, *[(1.0, 2.0)] * 8),
        PositionEvent,
    ),
    (ep.GESTURE_EVENT, m.DiscreteGesture(5, 18, 1), GestureEvent),
    (
        ep.RAW_GESTURE_EVENT,
        m.RawGesture("ab" * 8, 5, 18, 0.5, 0.0),
        RawGestureEvent,
    ),
    (
        ep.RAW_POSITION_EVENT,
        m.RawPosition("ab" * 8, 5, PART, PART, PART),
        RawPositionEvent,
    ),
    (
        ep.TARGET_EVENT,
        m.TargetEvent(5, (0, 0), (10, 20), (1, 1)),
        TargetEventModel,
    ),
    (
        ep.STREAM_SAMPLE_EVENT,
        m.StreamSample("imu", 5, [1.0, 2.0]),
        StreamSampleEvent,
    ),
    (
        ep.JOYSTICK_EVENT,
        m.Joystick(5, m.JoystickType.BODY, (4.0, -1.0), (0.1, 0.0), True),
        JoystickEvent,
    ),
]


@pytest.mark.parametrize("msg_type, msg, model", CASES)
def test_bus_messages_become_valid_json_events(msg_type, msg, model):
    event = bus_to_event(msg_type, msg.pack())
    assert EVENT_TYPES[event["type"]] == msg_type
    assert event["timestamp"] == 5
    # Valid against its documented schema, and JSON-serializable
    model.model_validate(event)
    json.dumps(event)


def test_gesture_event_uses_names():
    event = bus_to_event(ep.GESTURE_EVENT, m.DiscreteGesture(5, 18, 1).pack())
    assert event["gesture"] == "SMILE" and event["state"] == "ACTIVE"


def test_internal_messages_are_not_public():
    header = m.CameraFrameHeader("ab" * 8, 1, "shm", 0, 480, 640, 3)
    assert bus_to_event(ep.CAMERA_FRAME_EVENT, header.pack()) is None
    lean = m.RawLean("ab" * 8, 1, 1.0, 2.0)
    assert bus_to_event(ep.RAW_LEAN_EVENT, lean.pack()) is None


def test_engine_events_pass_through():
    data = dict(type="job", job=dict(id="x"))
    event = bus_to_event(ep.ENGINE_EVENT, m.EngineEvent(data).pack())
    assert event == data
    data = dict(type="settings", settings=dict(version=6))
    event = bus_to_event(ep.ENGINE_EVENT, m.EngineEvent(data).pack())
    assert event == data
    assert EVENT_TYPES["settings"] is ep.ENGINE_EVENT
