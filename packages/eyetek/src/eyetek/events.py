"""
The public event format: JSON versions of the internal bus messages.

Internally, workers exchange packed binary messages (messages.py) that may
change at any time. External consumers (the API's WebSocket, the public ZMQ
endpoint) get these JSON events instead, whose schema is part of the API.
"""

from typing import Literal

from pydantic import Field

from . import event_proxy as ep
from .config import ResponseModel
from .gestures import Gesture, GestureState
from .messages import (
    DiscreteGesture,
    EngineEvent,
    FilteredPosition,
    Joystick,
    JoystickType,
    RawGesture,
    RawPosition,
    StreamSample,
    TargetEvent,
)


XY = tuple[float, float]
XYZ = tuple[float, float, float]

# What drives a joystick (JoystickType's names)
JoystickName = Literal["body"]
assert set(JoystickName.__args__) == {t.name.lower() for t in JoystickType}


class PositionEvent(ResponseModel):
    """
    The fused screen position, in cm from the screen's top-left corner, with
    its estimated variance. `mixed_pos` is what moves the cursor; the
    per-component estimates are included for reference. Not sent in
    tracking modes without positions (Body), where joystick events move the
    cursor instead.
    """

    type: Literal["position"] = "position"
    timestamp: int = Field(description="Capture time of the frame (ms).")
    mixed_pos: XY
    mixed_var: XY
    eye_l_pos: XY
    eye_l_var: XY
    eye_r_pos: XY
    eye_r_var: XY
    head_pos: XY
    head_var: XY


class JoystickEvent(ResponseModel):
    """
    A joystick along the screen's axes (x right, y down). `velocity` has its
    dead zone and sensitivity applied: zero within the dead zone. It has no
    units: each app picks how fast velocity 1 moves its cursor (the web app:
    half its window's shorter side per second), and integrates it into a
    position itself. Sent for each camera frame while the joystick is
    tracked (`body`: leaning, in the Body tracking mode or with Body
    assist), and once at rest when it's lost while moving.
    """

    type: Literal["joystick"] = "joystick"
    timestamp: int = Field(description="Capture time of the frame (ms).")
    joystick: JoystickName = Field(description="What drives it.")
    angle: XY = Field(
        description="How far it's pushed from rest, in degrees, before the "
        "dead zone; what an angle is depends on the joystick (`body`: the "
        "lean from the resting posture)."
    )
    velocity: XY
    active: bool = Field(description="Whether it's outside the dead zone.")


class GestureEvent(ResponseModel):
    """A gesture started (ACTIVE) or ended (INACTIVE)."""

    type: Literal["gesture"] = "gesture"
    timestamp: int
    gesture: str
    state: Literal["ACTIVE", "INACTIVE"]


class RawGestureEvent(ResponseModel):
    """A camera's per-frame gesture probability, before discretizing."""

    type: Literal["raw_gesture"] = "raw_gesture"
    camera: str
    timestamp: int
    gesture: str
    signal: float
    variance: float


class RawPositionPartModel(ResponseModel):
    screen: XY
    pos: XYZ
    ori: XYZ
    rel_ori: XYZ


class RawPositionEvent(ResponseModel):
    """A camera's per-frame estimates, before fusing across cameras."""

    type: Literal["raw_position"] = "raw_position"
    camera: str
    timestamp: int
    eye_l: RawPositionPartModel
    eye_r: RawPositionPartModel
    head: RawPositionPartModel


class TargetEventModel(ResponseModel):
    """
    An on-screen target (e.g. during calibration), in screen pixels.
    `origin` is the offset of the drawing area on the screen.
    """

    type: Literal["target"] = "target"
    timestamp: int
    origin: XY
    coord: XY
    vel: XY = (0.0, 0.0)


class StreamSampleEvent(ResponseModel):
    """A sample of an external data stream (see StreamSample)."""

    type: Literal["stream"] = "stream"
    name: str
    timestamp: int
    values: list[float]


# Event type name -> bus message type, for subscriptions
EVENT_TYPES = {
    "position": ep.POSITION_EVENT,
    "gesture": ep.GESTURE_EVENT,
    "raw_position": ep.RAW_POSITION_EVENT,
    "raw_gesture": ep.RAW_GESTURE_EVENT,
    "target": ep.TARGET_EVENT,
    "stream": ep.STREAM_SAMPLE_EVENT,
    "joystick": ep.JOYSTICK_EVENT,
    "status": ep.ENGINE_EVENT,
    "job": ep.ENGINE_EVENT,
    "settings": ep.ENGINE_EVENT,
}

EventTypeName = Literal[
    "position",
    "gesture",
    "raw_position",
    "raw_gesture",
    "target",
    "stream",
    "joystick",
    "status",
    "job",
    "settings",
]
assert set(EventTypeName.__args__) == set(EVENT_TYPES)


def _gesture_name(value):
    try:
        return Gesture(value).name
    except ValueError:
        return str(value)


def _part(part):
    return dict(
        screen=tuple(part.screen),
        pos=tuple(part.pos),
        ori=tuple(part.ori),
        rel_ori=tuple(part.rel_ori),
    )


def message_to_event(msg):
    """JSON-ready event dict for a bus message, or None if not public."""
    if isinstance(msg, FilteredPosition):
        return dict(
            type="position",
            timestamp=msg.timestamp,
            mixed_pos=tuple(msg.mixed_pos),
            mixed_var=tuple(msg.mixed_var),
            eye_l_pos=tuple(msg.eye_l_pos),
            eye_l_var=tuple(msg.eye_l_var),
            eye_r_pos=tuple(msg.eye_r_pos),
            eye_r_var=tuple(msg.eye_r_var),
            head_pos=tuple(msg.head_pos),
            head_var=tuple(msg.head_var),
        )
    if isinstance(msg, DiscreteGesture):
        return dict(
            type="gesture",
            timestamp=msg.timestamp,
            gesture=_gesture_name(msg.type),
            state=GestureState(msg.state).name,
        )
    if isinstance(msg, RawGesture):
        return dict(
            type="raw_gesture",
            camera=msg.camera,
            timestamp=msg.timestamp,
            gesture=_gesture_name(msg.type),
            signal=msg.signal,
            variance=msg.variance,
        )
    if isinstance(msg, RawPosition):
        return dict(
            type="raw_position",
            camera=msg.camera,
            timestamp=msg.timestamp,
            eye_l=_part(msg.eye_l),
            eye_r=_part(msg.eye_r),
            head=_part(msg.head),
        )
    if isinstance(msg, TargetEvent):
        return dict(
            type="target",
            timestamp=msg.timestamp,
            origin=tuple(msg.origin),
            coord=tuple(msg.coord),
            vel=tuple(msg.vel),
        )
    if isinstance(msg, Joystick):
        return dict(
            type="joystick",
            timestamp=msg.timestamp,
            joystick=JoystickType(msg.type).name.lower(),
            angle=tuple(msg.angle),
            velocity=tuple(msg.velocity),
            active=bool(msg.active),
        )
    if isinstance(msg, EngineEvent):
        return dict(msg.data)
    if isinstance(msg, StreamSample):
        return dict(
            type="stream",
            name=msg.name,
            timestamp=msg.timestamp,
            values=list(msg.values),
        )
    return None


def bus_to_event(msg_type, payload):
    """Convert a raw bus message (type, payload bytes) into an event dict."""
    if msg_type not in EVENT_TYPES.values():
        return None
    return message_to_event(ep.unpack_event_message(msg_type, payload))
