"""The HTTP API application: REST and WebSocket endpoints plus the web UI."""

import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from pydantic.json_schema import models_json_schema

from ..engine import EngineBusy, EngineError
from ..events import (
    GestureEvent,
    JoystickEvent,
    PositionEvent,
    RawGestureEvent,
    RawPositionEvent,
    StreamSampleEvent,
    TargetEventModel,
)
from ..pipeline import PipelineError
from ..registry import ModelNotFound
from ..settings import ProfileError, ProfileNotFound, SettingsTooNew
from . import routes, sessions, video, ws
from .schemas import API_VERSION, JobEvent, SettingsEvent, StatusEvent
from .security import SecurityConfig, SecurityMiddleware


logger = logging.getLogger(__name__)


API_PREFIX = "/api/v1"

# Origins of the web UI's development server (`npm run dev`), for calling
# the API directly rather than through its proxy
DEV_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}

# The web UI, built from webui/ by `just webui-build` (not committed; the
# package's builds include it). Without it, a placeholder page is served.
# EYETEK_WEBUI_DIR can point elsewhere.
WEBUI_DIR_ENV_VAR = "EYETEK_WEBUI_DIR"
WEBUI_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "webui")
PLACEHOLDER_PAGE = os.path.join(os.path.dirname(__file__), "placeholder.html")

# Event messages (WebSocket and public ZMQ stream) aren't REST responses,
# so they are added to the OpenAPI schema explicitly for client generators
EVENT_MODELS = [
    PositionEvent,
    GestureEvent,
    RawPositionEvent,
    RawGestureEvent,
    TargetEventModel,
    StreamSampleEvent,
    JoystickEvent,
    StatusEvent,
    JobEvent,
    SettingsEvent,
]


def _error(status):
    async def handler(request, exc):
        detail = exc.args[0] if exc.args else str(exc)
        return JSONResponse(status_code=status, content=dict(detail=detail))

    return handler


def _install_openapi(app):
    default = app.openapi

    def openapi():
        if app.openapi_schema:
            return app.openapi_schema
        schema = default()
        _, defs = models_json_schema(
            [(m, "serialization") for m in EVENT_MODELS],
            ref_template="#/components/schemas/{model}",
        )
        components = schema.setdefault("components", {})
        schemas = components.setdefault("schemas", {})
        for name, definition in defs.get("$defs", {}).items():
            schemas.setdefault(name, definition)  # keep FastAPI's own
        app.openapi_schema = schema
        return schema

    app.openapi = openapi


class WebUIFiles(StaticFiles):
    """
    The web UI's files, falling back to index.html for unknown paths that
    look like pages (no file extension, outside /api), so that the
    single-page app's own routes (e.g. /tracking/calibrate) load the app.

    Files in assets/ have their content's hash in their names, so browsers
    may keep them; everything else (index.html above all) is checked with
    the server each time, so a new build shows up on the next reload.
    """

    async def get_response(self, path, scope):
        path = path.replace("\\", "/")  # Windows separators
        try:
            response = await super().get_response(path, scope)
        except HTTPException as e:
            is_page = "." not in path.rsplit("/", 1)[-1]
            if e.status_code != 404 or not is_page or path.startswith("api/"):
                raise
            response = await super().get_response("index.html", scope)
            path = "index.html"
        if path.startswith("assets/"):
            cache = "public, max-age=31536000, immutable"
        else:
            cache = "no-cache"
        response.headers["Cache-Control"] = cache
        return response


def get_webui_dir():
    return os.environ.get(WEBUI_DIR_ENV_VAR) or WEBUI_DIR


def create_app(engine=None, security=None, dev=False, webui_dir=None):
    """
    Build the API app around an Engine. Without an engine (e.g. to export
    the OpenAPI schema), endpoints that need one answer 503.
    """
    app = FastAPI(
        title="Eyetek",
        # The API's version, not the package's (see /api/v1/info), so the
        # schema only changes when the API does
        version=API_VERSION,
        summary="Webcam eye, head, and gesture tracking.",
        # Simple operation ids make for readable generated clients
        generate_unique_id_function=lambda route: route.name,
    )
    app.state.engine = engine

    app.add_exception_handler(PipelineError, _error(400))
    app.add_exception_handler(EngineBusy, _error(409))
    app.add_exception_handler(EngineError, _error(409))
    app.add_exception_handler(ModelNotFound, _error(404))
    app.add_exception_handler(ProfileNotFound, _error(404))
    app.add_exception_handler(ProfileError, _error(400))
    app.add_exception_handler(SettingsTooNew, _error(409))

    app.include_router(routes.router, prefix=API_PREFIX)
    app.include_router(ws.router, prefix=API_PREFIX)
    app.include_router(sessions.router, prefix=API_PREFIX)
    app.include_router(video.router, prefix=API_PREFIX)

    security = security or SecurityConfig()
    if dev:
        security.allowed_origins |= DEV_ORIGINS
        app.add_middleware(
            CORSMiddleware,
            allow_origins=sorted(DEV_ORIGINS),
            allow_methods=["*"],
            allow_headers=["*"],
            allow_credentials=True,
        )
    app.add_middleware(SecurityMiddleware, config=security)

    # Web UI at the root, registered last so /api never falls through to it
    webui_dir = webui_dir or get_webui_dir()
    if os.path.isfile(os.path.join(webui_dir, "index.html")):
        app.mount("/", WebUIFiles(directory=webui_dir, html=True))
    else:
        logger.warning("Web UI not found in %s", webui_dir)

        @app.get("/", include_in_schema=False)
        def placeholder():
            return FileResponse(PLACEHOLDER_PAGE)

    _install_openapi(app)
    return app
