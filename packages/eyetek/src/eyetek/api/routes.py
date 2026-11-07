"""REST endpoints of the HTTP API (version 1), under /api/v1."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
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
from ..settings import ProfileInfo, Settings
from .schemas import (
    CreateProfile,
    Health,
    Info,
    Meta,
    ModelUpdate,
    ProfileUpdate,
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


ProfileQuery = Annotated[
    str | None,
    Query(
        alias="profile",
        description="A profile's id, for its settings rather than the "
        "active profile's.",
    ),
]


def _settings_of(engine, profile_id):
    if profile_id is None:
        return engine.settings.get()
    return engine.settings.settings_of(profile_id)


@router.get("/models/{kind}/active/{camera_uid}")
def get_active_model(
    kind: ModelKind,
    camera_uid: str,
    engine: EngineDep,
    profile_id: ProfileQuery = None,
) -> ModelInfo | None:
    """
    The model a camera uses: the one the (active, or given) profile chose,
    else the newest made for the camera.
    """
    settings = _settings_of(engine, profile_id)
    return engine.registry.active(kind, camera_uid, settings)


# --- Gestures --------------------------------------------------------------


@router.get("/gestures/{camera_uid}")
def get_camera_gestures(
    camera_uid: str, engine: EngineDep, profile_id: ProfileQuery = None
) -> CameraGestures:
    """
    A camera's gesture model (the active, or given, profile's) and
    recordings, including recordings waiting for the next training.
    """
    return engine.camera_gestures(camera_uid, profile_id)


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
    """
    The settings in use: the machine's, with the active profile's
    tracking, gesture and mouse settings.
    """
    return engine.settings.get()


@router.patch("/settings")
def update_settings(
    engine: EngineDep, patch: Annotated[dict, Body()]
) -> Settings:
    """
    Merge a partial settings object. Tracking, gesture and mouse settings
    are saved in the active profile; the others are the machine's, which
    every profile shares. In the calibrations and models maps, null removes
    a camera's entry.
    """
    try:
        return engine.settings.update(patch)
    except ValidationError as e:
        raise HTTPException(
            422, e.errors(include_url=False, include_context=False)
        )


# --- Profiles --------------------------------------------------------------


@router.get("/profiles")
def list_profiles(engine: EngineDep) -> list[ProfileInfo]:
    """Every profile: the Default one first, then the others by name."""
    return engine.settings.profiles()


@router.post("/profiles")
def create_profile(req: CreateProfile, engine: EngineDep) -> ProfileInfo:
    """
    Add a profile: its own tracking, gesture and mouse settings, starting
    as a copy of another profile's. It isn't made active.
    """
    return engine.create_profile(req.name, req.id, req.copy_from)


@router.get("/profiles/{profile_id}")
def get_profile(profile_id: str, engine: EngineDep) -> ProfileInfo:
    return engine.settings.profile(profile_id)


@router.patch("/profiles/{profile_id}")
def rename_profile(
    profile_id: str, req: ProfileUpdate, engine: EngineDep
) -> ProfileInfo:
    return engine.rename_profile(profile_id, req.name)


@router.delete("/profiles/{profile_id}", status_code=204)
def delete_profile(profile_id: str, engine: EngineDep) -> None:
    """Delete a profile. If it's the active one, Default becomes active."""
    engine.delete_profile(profile_id)


@router.get("/profiles/{profile_id}/settings")
def get_profile_settings(profile_id: str, engine: EngineDep) -> Settings:
    """
    The settings with a profile's tracking, gesture and mouse settings,
    whether or not it's the active profile.
    """
    return engine.settings.settings_of(profile_id)


@router.patch("/profiles/{profile_id}/settings")
def update_profile_settings(
    profile_id: str, engine: EngineDep, patch: Annotated[dict, Body()]
) -> Settings:
    """
    Merge a partial settings object into a profile's, whether or not it's
    the active profile; returns its settings. As with PATCH /settings, the
    settings other than tracking, gestures and mouse are the machine's.
    """
    try:
        return engine.settings.update(patch, profile_id)
    except ValidationError as e:
        raise HTTPException(
            422, e.errors(include_url=False, include_context=False)
        )


@router.post("/profiles/{profile_id}/activate")
def activate_profile(profile_id: str, engine: EngineDep) -> EngineStatus:
    """
    Use a profile's settings from now on. Tracking that runs as the
    settings describe restarts with them.
    """
    return engine.activate_profile(profile_id)
