"""
What the sync and async clients share: connection settings, the API's
requests (described once, executed by either client), errors, and events.
"""

import os

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, TypeAdapter

from . import models as m


DEFAULT_URL = "http://127.0.0.1:8080"
URL_ENV_VAR = "EYETEK_URL"
TOKEN_ENV_VAR = "EYETEK_TOKEN"
API_PREFIX = "/api/v1"

# Default of optional arguments that a request leaves out when not given
# (for start: keep the running pipeline's overrides and client)
UNSET = object()


# --- Errors ----------------------------------------------------------------


class EyetekError(Exception):
    """An error reported by the Eyetek server (or failing to reach it)."""

    def __init__(self, detail, status_code=None):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class BadRequest(EyetekError):
    """400/422: the request is invalid (e.g. an unknown camera)."""


class Unauthorized(EyetekError):
    """401/403: missing or wrong token, or a refused host or origin."""


class NotFound(EyetekError):
    """404: no such model or job."""


class Busy(EyetekError):
    """409: the server is busy (e.g. calibrating) or already recording."""


def error_for(status_code, detail):
    cls = {
        400: BadRequest,
        401: Unauthorized,
        403: Unauthorized,
        404: NotFound,
        409: Busy,
        422: BadRequest,
    }.get(status_code, EyetekError)
    return cls(detail, status_code)


# --- Events ----------------------------------------------------------------


EVENT_MODELS = {
    "position": m.PositionEvent,
    "gesture": m.GestureEvent,
    "raw_position": m.RawPositionEvent,
    "raw_gesture": m.RawGestureEvent,
    "target": m.TargetEventModel,
    "stream": m.StreamSampleEvent,
    "joystick": m.JoystickEvent,
    "status": m.StatusEvent,
    "job": m.JobEvent,
    "settings": m.SettingsEvent,
}

DEFAULT_EVENT_TYPES = ("position", "gesture", "status", "job")


def parse_event(data):
    """
    An event message as its model (e.g. PositionEvent). Unknown event types
    (from a newer server) are returned as plain dicts.
    """
    kind = data.get("type")
    if kind == "error":
        raise EyetekError(data.get("detail"))
    model = EVENT_MODELS.get(kind)
    return model.model_validate(data) if model else data


# --- Connection ------------------------------------------------------------


@dataclass
class Connection:
    url: str
    token: str | None = None

    @classmethod
    def create(cls, url=None, token=None):
        url = (url or os.environ.get(URL_ENV_VAR) or DEFAULT_URL).rstrip("/")
        token = token or os.environ.get(TOKEN_ENV_VAR)
        return cls(url, token)

    @property
    def headers(self):
        if self.token:
            return {"Authorization": f"Bearer {self.token}"}
        return {}

    def ws_url(self, path, **query):
        """WebSocket URL of an API path."""
        parts = urlsplit(self.url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        query = {k: v for k, v in query.items() if v is not None}
        return urlunsplit(
            (scheme, parts.netloc, API_PREFIX + path, urlencode(query), "")
        )


# --- Requests --------------------------------------------------------------


@dataclass
class Request:
    method: str
    path: str
    response: Any = None  # model (or type) the response parses into
    params: dict = field(default_factory=dict)
    body: Any = None

    def json(self):
        body = self.body
        if isinstance(body, BaseModel):
            return body.model_dump(mode="json", exclude_unset=True)
        return body

    def parse(self, status_code, data):
        if status_code == 204 or self.response is None:
            return None
        return TypeAdapter(self.response).validate_python(data)


def _profile_param(profile_id):
    return {"profile": profile_id} if profile_id else {}


def _model(model, value):
    """Accept a model instance or a dict for a request body."""
    if value is None or isinstance(value, BaseModel):
        return value
    return model.model_validate(value)


class Requests:
    """Every request of the API, by client method name."""

    @staticmethod
    def health():
        return Request("GET", "/health", m.Health)

    @staticmethod
    def info():
        return Request("GET", "/info", m.Info)

    @staticmethod
    def status():
        return Request("GET", "/status", m.EngineStatus)

    @staticmethod
    def meta():
        return Request("GET", "/meta", m.Meta)

    @staticmethod
    def cameras():
        return Request("GET", "/cameras", list[m.CameraModel])

    @staticmethod
    def pipeline():
        return Request("GET", "/pipeline", m.PipelineStatus)

    @staticmethod
    def apply(config=None):
        config = _model(m.PipelineConfig, config or {})
        return Request("PUT", "/pipeline", m.EngineStatus, body=config)

    @staticmethod
    def start(overrides=UNSET, client=UNSET):
        options = dict(overrides=overrides, client=client)
        options = {k: v for k, v in options.items() if v is not UNSET}
        body = m.StartPipeline(**options) if options else None
        return Request("POST", "/pipeline/start", m.EngineStatus, body=body)

    @staticmethod
    def stop():
        return Request("POST", "/pipeline/stop", m.EngineStatus)

    @staticmethod
    def recording():
        return Request("GET", "/recording", m.RecordingInfo | None)

    @staticmethod
    def start_recording(kind="record", extra=None, plugins=None):
        body = m.StartRecording(kind=kind, extra=extra, plugins=plugins)
        return Request("POST", "/recording", m.RecordingInfo, body=body)

    @staticmethod
    def stop_recording():
        return Request("POST", "/recording/stop", m.RecordingInfo | None)

    @staticmethod
    def models(kind, camera_uid=None):
        params = {"camera_uid": camera_uid} if camera_uid else {}
        return Request(
            "GET", f"/models/{kind}", list[m.ModelInfo], params=params
        )

    @staticmethod
    def model(kind, model_id):
        return Request("GET", f"/models/{kind}/{model_id}", m.ModelInfo)

    @staticmethod
    def active_model(kind, camera_uid, profile_id=None):
        return Request(
            "GET",
            f"/models/{kind}/active/{camera_uid}",
            m.ModelInfo | None,
            params=_profile_param(profile_id),
        )

    @staticmethod
    def label_model(kind, model_id, label):
        body = m.ModelUpdate(label=label)
        return Request(
            "PATCH", f"/models/{kind}/{model_id}", m.ModelInfo, body=body
        )

    @staticmethod
    def delete_model(kind, model_id):
        return Request("DELETE", f"/models/{kind}/{model_id}")

    @staticmethod
    def camera_gestures(camera_uid, profile_id=None):
        return Request(
            "GET",
            f"/gestures/{camera_uid}",
            m.CameraGestures,
            params=_profile_param(profile_id),
        )

    @staticmethod
    def train_gestures(camera_uid, activate=True, label=None):
        body = m.TrainGestures(activate=activate, label=label)
        return Request(
            "POST", f"/gestures/{camera_uid}/train", m.JobInfo, body=body
        )

    @staticmethod
    def jobs():
        return Request("GET", "/jobs", list[m.JobInfo])

    @staticmethod
    def job(job_id):
        return Request("GET", f"/jobs/{job_id}", m.JobInfo)

    @staticmethod
    def cancel_job(job_id):
        return Request("DELETE", f"/jobs/{job_id}", m.JobInfo)

    @staticmethod
    def settings():
        return Request("GET", "/settings", m.Settings)

    @staticmethod
    def update_settings(patch):
        return Request("PATCH", "/settings", m.Settings, body=dict(patch))

    @staticmethod
    def profiles():
        return Request("GET", "/profiles", list[m.ProfileInfo])

    @staticmethod
    def create_profile(name, profile_id=None, copy_from=None):
        options = dict(id=profile_id, copy_from=copy_from)
        options = {k: v for k, v in options.items() if v is not None}
        body = m.CreateProfile(name=name, **options)
        return Request("POST", "/profiles", m.ProfileInfo, body=body)

    @staticmethod
    def rename_profile(profile_id, name):
        body = m.ProfileUpdate(name=name)
        return Request(
            "PATCH", f"/profiles/{profile_id}", m.ProfileInfo, body=body
        )

    @staticmethod
    def delete_profile(profile_id):
        return Request("DELETE", f"/profiles/{profile_id}")

    @staticmethod
    def profile_settings(profile_id):
        return Request("GET", f"/profiles/{profile_id}/settings", m.Settings)

    @staticmethod
    def update_profile_settings(profile_id, patch):
        return Request(
            "PATCH",
            f"/profiles/{profile_id}/settings",
            m.Settings,
            body=dict(patch),
        )

    @staticmethod
    def activate_profile(profile_id):
        return Request(
            "POST", f"/profiles/{profile_id}/activate", m.EngineStatus
        )


def ingest_message(kind, **fields):
    """A message for the ingest WebSocket (None fields are left out)."""
    return dict(
        type=kind, **{k: v for k, v in fields.items() if v is not None}
    )
