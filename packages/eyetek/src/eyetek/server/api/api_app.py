import logging
from fastapi import FastAPI
from pydantic import BaseModel

from eyetek.common import (
    get_finetune_model_paths,
    get_platform_info as _get_platform_info,
    )

from ..assets import get_base_model_path
from ..camera import list_opencv_cameras


logger = logging.getLogger(__name__)

app = FastAPI()


class StatusResponse(BaseModel):
    time: int
    running: bool
    recording: bool
    calibrating: bool
    calib_progress: float | None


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


class Model(BaseModel):

    path: str


class ModelResponse(BaseModel):

    base: Model
    user: list[Model]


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
    user_paths = get_finetune_model_paths()
    return ModelResponse(
        base=Model(path=base_path),
        user=[Model(path=p) for p in user_paths],
        )


@app.post('/start_server')
def start_server():
    mgr = app.state.server_manager
    mgr.start_server()
    return {}


@app.post('/stop_server')
def stop_server():
    mgr = app.state.server_manager
    mgr.stop_server()
    return {}


@app.post('/start_record')
def start_record():
    mgr = app.state.server_manager
    mgr.start_record()
    return {}


@app.post('/stop_record')
def stop_record():
    mgr = app.state.server_manager
    mgr.stop_record()
    return {}


@app.post('/start_calibrate')
def start_calibrate():
    mgr = app.state.server_manager
    mgr.start_calibrate()
    return {}


@app.post('/stop_calibrate')
def stop_calibrate():
    mgr = app.state.server_manager
    mgr.stop_calibrate()
    return {}
