import logging
import yaml

from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from pydantic import BaseModel

from eyetek.common import (
    get_calib_model_paths,
    get_platform_info as _get_platform_info,
    )

from ..assets import get_base_model_path
from ..camera import list_opencv_cameras


logger = logging.getLogger(__name__)

app = FastAPI()


# Turn all RuntimeError exceptions directly into HTTP errors
@app.exception_handler(RuntimeError)
async def runtime_error_handler(request, exc):
    raise HTTPException(status_code=400, detail=str(exc))


class StatusResponse(BaseModel):
    time: int
    streaming: bool
    recording: bool
    calibrating: bool
    broadcasting: bool
    calib_progress: float | None
    event_port: int
    sink_port: int
    video_port: int


class PlatformResponse(BaseModel):
    system: str
    node: str
    release: str
    version: str
    machine: str
    processor: str
    node_id: int
    instance_uid: str
    platform_name: str


class CameraResponse(BaseModel):

    index: int
    name: str
    backend_code: int
    backend_name: str
    path: str
    vid: int | None
    pid: int | None
    platform_name: str
    camera_uid: str


class ModelInfo(BaseModel):

    path: str


class ModelResponse(BaseModel):

    base: ModelInfo
    user: list[ModelInfo]


class StartRecordRequest(BaseModel):

    out_path: str | None = None


class StartRecordResponse(BaseModel):

    out_path: str


@app.get('/status')
def get_status() -> StatusResponse:
    mgr = app.state.server_manager
    result = mgr.get_status()
    return StatusResponse(**result)


@app.get('/platform')
def get_platform_info() -> PlatformResponse:
    info = _get_platform_info()
    return PlatformResponse(**info)


@app.get('/cameras')
def list_cameras() -> list[CameraResponse]:
    cameras = list_opencv_cameras()
    return [CameraResponse(**info._asdict()) for info in cameras]


@app.get('/models')
def list_models() -> ModelResponse:
    base_path = get_base_model_path()
    user_paths = get_calib_model_paths()
    return ModelResponse(
        base=ModelInfo(path=base_path),
        user=[ModelInfo(path=p) for p in user_paths],
        )


@app.post('/start_stream')
def start_stream():
    mgr = app.state.server_manager
    mgr.start_stream()
    return {}


@app.post('/stop_stream')
def stop_stream() -> None:
    mgr = app.state.server_manager
    mgr.stop_stream()
    return None


@app.post('/start_record')
def start_record(req: StartRecordRequest) -> StartRecordResponse:
    mgr = app.state.server_manager
    out_path = mgr.start_record(out_path=req.out_path)
    return StartRecordResponse(out_path=out_path)


@app.post('/stop_record')
def stop_record() -> None:
    mgr = app.state.server_manager
    mgr.stop_record()
    return None


@app.post('/start_calibrate')
def start_calibrate() -> None:
    mgr = app.state.server_manager
    mgr.start_calibrate()
    return None


@app.post('/stop_calibrate')
def stop_calibrate() -> None:
    mgr = app.state.server_manager
    mgr.stop_calibrate()
    return None


def get_openapi_yaml():
    openapi_spec = app.openapi()
    return yaml.dump(openapi_spec, sort_keys=False)


def use_route_names_as_operation_ids(app: FastAPI) -> None:
    """
    Simplifies operation IDs so that generated API clients have simpler
    function names. Should be called only after all routes have been added.
    """
    for route in app.routes:
        if isinstance(route, APIRoute):
            route.operation_id = route.name  # the function's name


use_route_names_as_operation_ids(app)
