"""REST endpoints of the HTTP API (version 1), under /api/v1."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import ValidationError

from .. import __version__
from ..common import get_platform_info
from ..config import PipelineConfig
from ..device import get_device
from ..engine import (
    CameraGestures,
    CameraModel,
    EngineStatus,
    PipelineStatus,
    RecordingInfo,
)
from ..jobs import JobInfo
from ..plugin import validate_plugins
from ..registry import ModelInfo, ModelKind
from ..screen import describe_screen
from ..settings import Settings
from .schemas import (
    Health,
    ScreenInfo,
    Info,
    Meta,
    ModelUpdate,
    StartPipeline,
    StartRecording,
    TrainGestures,
    get_meta,
)


router = APIRouter()


def get_engine(request: Request):
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        raise HTTPException(503, "Engine not running")
    return engine


EngineDep = Annotated[object, Depends(get_engine)]


# --- Server ----------------------------------------------------------------


@router.get("/health")
def health() -> Health:
    return Health()


@router.get("/info")
def get_info(engine: EngineDep) -> Info:
    return Info(
        version=__version__,
        platform=get_platform_info(),
        device=str(get_device()),
        public=engine.public,
    )


@router.get("/status")
def get_status(engine: EngineDep) -> EngineStatus:
    return engine.status()


@router.get("/meta")
def get_metadata() -> Meta:
    """Gestures, tracking modes and dwell presets."""
    return get_meta()


@router.post("/screen")
def describe_client_screen(
    client: Annotated[dict, Body()] = None,
) -> ScreenInfo:
    """
    The client's screen and its pixel density (pixels per inch and cm, in
    the client's own pixels), from what the client knows about its screen
    (window position and size, screen size) and what the OS reports. Clients
    need the density to place positions (cm) on screen.
    """
    screen = describe_screen(client or {})
    screen["pxPerCm"] = screen["physicalDotsPerInch"] / 2.54
    return ScreenInfo.model_validate(screen)


@router.get("/cameras")
def list_cameras(engine: EngineDep) -> list[CameraModel]:
    return [CameraModel(**c._asdict()) for c in engine.list_cameras()]


# --- Pipeline --------------------------------------------------------------


@router.get("/pipeline")
def get_pipeline(engine: EngineDep) -> PipelineStatus:
    return engine.status().pipeline


@router.put("/pipeline")
def apply_pipeline(config: PipelineConfig, engine: EngineDep) -> EngineStatus:
    """Run this pipeline, restarting it only if something changed."""
    return engine.apply(config)


@router.post("/pipeline/start")
def start_pipeline(
    engine: EngineDep, req: StartPipeline | None = None
) -> EngineStatus:
    """
    Run the pipeline described by the settings, with optional overrides
    for this run only. While it runs, starting again applies changed
    settings, and keeps the overrides unless the request replaces them.
    """
    options = req.model_dump(exclude_unset=True) if req else {}
    try:
        return engine.start_pipeline(**options)
    except ValidationError as e:
        raise HTTPException(
            422, e.errors(include_url=False, include_context=False)
        )


@router.post("/pipeline/stop")
def stop_pipeline(engine: EngineDep) -> EngineStatus:
    return engine.stop_pipeline()


# --- Recording -------------------------------------------------------------


@router.get("/recording")
def get_recording(engine: EngineDep) -> RecordingInfo | None:
    return engine.status().recording


@router.post("/recording")
def start_recording(
    engine: EngineDep, req: StartRecording | None = None
) -> RecordingInfo:
    req = req or StartRecording()
    if req.plugins:
        try:
            validate_plugins(req.plugins)
        except (ImportError, TypeError) as e:
            raise HTTPException(400, f"Invalid plugins: {e}")
    return engine.start_recording(
        kind=req.kind, extra=req.extra, plugins=req.plugins
    )


@router.post("/recording/stop")
def stop_recording(engine: EngineDep) -> RecordingInfo | None:
    return engine.stop_recording()


# --- Models ----------------------------------------------------------------


@router.get("/models/{kind}")
def list_models(
    kind: ModelKind, engine: EngineDep, camera_uid: str | None = None
) -> list[ModelInfo]:
    return engine.registry.list(kind, camera_uid=camera_uid)


@router.get("/models/{kind}/{model_id}")
def get_model(kind: ModelKind, model_id: str, engine: EngineDep) -> ModelInfo:
    return engine.registry.get(kind, model_id)


@router.patch("/models/{kind}/{model_id}")
def update_model(
    kind: ModelKind, model_id: str, update: ModelUpdate, engine: EngineDep
) -> ModelInfo:
    return engine.registry.update(kind, model_id, label=update.label)


@router.delete("/models/{kind}/{model_id}", status_code=204)
def delete_model(kind: ModelKind, model_id: str, engine: EngineDep) -> None:
    engine.registry.delete(kind, model_id)


@router.get("/models/{kind}/active/{camera_uid}")
def get_active_model(
    kind: ModelKind, camera_uid: str, engine: EngineDep
) -> ModelInfo | None:
    """The model a camera uses by default."""
    return engine.registry.active(kind, camera_uid, engine.settings.get())


# --- Gestures --------------------------------------------------------------


@router.get("/gestures/{camera_uid}")
def get_camera_gestures(camera_uid: str, engine: EngineDep) -> CameraGestures:
    """
    A camera's gesture model and recordings, including recordings waiting
    for the next training.
    """
    return engine.camera_gestures(camera_uid)


@router.post("/gestures/{camera_uid}/train")
def train_camera_gestures(
    camera_uid: str, engine: EngineDep, req: TrainGestures | None = None
) -> JobInfo:
    """
    Retrain a camera's gesture model on the newest recording of each
    gesture. The new model becomes the camera's active one (unless
    `activate` is false); follow the job for progress.
    """
    req = req or TrainGestures()
    if not engine.camera_gestures(camera_uid).recordings:
        raise HTTPException(400, "No gesture recordings for this camera")
    return engine.train_gestures(
        camera_uid, activate=req.activate, label=req.label
    )


# --- Jobs ------------------------------------------------------------------


@router.get("/jobs")
def list_jobs(engine: EngineDep) -> list[JobInfo]:
    return engine.jobs.list()


@router.get("/jobs/{job_id}")
def get_job(job_id: str, engine: EngineDep) -> JobInfo:
    try:
        return engine.jobs.get(job_id)
    except KeyError:
        raise HTTPException(404, f"No job {job_id!r}")


@router.delete("/jobs/{job_id}")
def cancel_job(job_id: str, engine: EngineDep) -> JobInfo:
    try:
        return engine.jobs.cancel(job_id)
    except KeyError:
        raise HTTPException(404, f"No job {job_id!r}")


# --- Settings --------------------------------------------------------------


@router.get("/settings")
def get_settings(engine: EngineDep) -> Settings:
    return engine.settings.get()


@router.patch("/settings")
def update_settings(
    engine: EngineDep, patch: Annotated[dict, Body()]
) -> Settings:
    """
    Merge a partial settings object. In the calibrations and models maps,
    null removes a camera's entry.
    """
    try:
        return engine.settings.update(patch)
    except ValidationError as e:
        raise HTTPException(
            422, e.errors(include_url=False, include_context=False)
        )
