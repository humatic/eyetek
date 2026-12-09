"""
Python client for the Eyetek server.

    from eyetek_client import Eyetek

    with Eyetek() as eyetek:
        eyetek.start()
        for event in eyetek.events(["position", "gesture"]):
            ...

The response and event models (eyetek_client.models) are generated from
the server's API schema.
"""

from importlib.metadata import PackageNotFoundError, version

from . import models
from ._base import (
    BadRequest,
    Busy,
    EyetekError,
    NotFound,
    Unauthorized,
    parse_event,
)
from .aio import AsyncEyetek, AsyncIngest
from .client import Eyetek, Ingest
from .models import (
    EngineStatus,
    GestureEvent,
    JobEvent,
    PipelineConfig,
    PositionEvent,
    SettingsEvent,
    StatusEvent,
)
from .screen import px_per_cm
from .server import serve

try:
    __version__ = version("eyetek-client")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0+unknown"

__all__ = [
    "AsyncEyetek",
    "AsyncIngest",
    "BadRequest",
    "Busy",
    "EngineStatus",
    "Eyetek",
    "EyetekError",
    "GestureEvent",
    "Ingest",
    "JobEvent",
    "NotFound",
    "PipelineConfig",
    "PositionEvent",
    "SettingsEvent",
    "StatusEvent",
    "Unauthorized",
    "models",
    "parse_event",
    "px_per_cm",
    "serve",
]
