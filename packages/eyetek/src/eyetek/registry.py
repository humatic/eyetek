"""
Registry of trained models: tracking calibrations (fine-tuned gaze models)
and gesture models.

Models stay where training writes them (the app's calib/ and gesture/
directories). A model's id is its file name. Optional metadata (camera,
label, settings) lives in a JSON file next to it with the same stem.
"""

import json
import logging
import os
import re
import threading
import torch

from typing import Literal

from pydantic import Field

from .common import get_calib_dir, get_gesture_dir
from .config import ResponseModel


logger = logging.getLogger(__name__)


ModelKind = Literal["tracking", "gesture"]

MODEL_ID_RE = re.compile(r"^[\w.-]+\.pt$")

# finetune_model names models model_<unix time>_<loss x 100>.pt
TRACKING_NAME_RE = re.compile(r"^model_(\d+)_(\d+)\.pt$")

BASE_MODEL_ID = "base"


class ModelNotFound(KeyError):
    pass


class ModelInfo(ResponseModel):
    id: str
    kind: ModelKind
    camera_uid: str | None = Field(
        default=None,
        description="Camera the model was trained for (unknown for "
        "tracking calibrations made before the registry existed).",
    )
    created_ms: int | None = None
    label: str | None = None
    loss: float | None = Field(
        default=None, description="Final training loss (tracking models)."
    )
    gestures: list[str] = Field(
        default_factory=list,
        description="Gestures the model was trained on (gesture models).",
    )
    recordings: dict[str, str] = Field(
        default_factory=dict,
        description="The recording (folder name) each gesture was trained "
        "on (gesture models).",
    )
    usable: bool = True
    problem: str | None = Field(
        default=None, description="Why the model can't be used, if not."
    )
    meta: dict = Field(
        default_factory=dict,
        description="Other metadata saved with the model (e.g. settings).",
    )


def _meta_path(model_path):
    return os.path.splitext(model_path)[0] + ".json"


def _read_meta(model_path):
    try:
        with open(_meta_path(model_path), "r") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        logger.warning("Unreadable model metadata for %s: %s", model_path, e)
        return {}


def _write_meta(model_path, meta):
    path = _meta_path(model_path)
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(meta, f, indent=2)
    os.replace(tmp, path)


class ModelRegistry:
    def __init__(self, calib_dir=None, gesture_dir=None):
        self._dirs = dict(tracking=calib_dir, gesture=gesture_dir)
        self._lock = threading.Lock()
        self._gesture_cache = {}  # path -> (mtime, info fields)

    def model_dir(self, kind):
        """Directory holding models of a kind (created if needed)."""
        path = self._dirs[kind]
        if path:
            os.makedirs(path, exist_ok=True)
            return path
        return get_calib_dir() if kind == "tracking" else get_gesture_dir()

    def _paths(self, kind):
        folder = self.model_dir(kind)
        names = [n for n in os.listdir(folder) if MODEL_ID_RE.match(n)]
        return [os.path.join(folder, n) for n in sorted(names)]

    def path(self, kind, model_id):
        """File path of a model; raises ModelNotFound if it doesn't exist."""
        if not MODEL_ID_RE.match(model_id or ""):
            raise ModelNotFound(f"Invalid model id: {model_id!r}")
        path = os.path.join(self.model_dir(kind), model_id)
        if not os.path.isfile(path):
            raise ModelNotFound(f"No {kind} model {model_id!r}")
        return path

    # --- Reading ------------------------------------------------------------

    def _tracking_info(self, path):
        model_id = os.path.basename(path)
        meta = _read_meta(path)
        created_ms = meta.pop("created_ms", None)
        loss = meta.pop("loss", None)
        m = TRACKING_NAME_RE.match(model_id)
        if m:
            created_ms = created_ms or int(m.group(1)) * 1000
            loss = loss if loss is not None else int(m.group(2)) / 100
        return ModelInfo(
            id=model_id,
            kind="tracking",
            camera_uid=meta.pop("camera_uid", None),
            created_ms=created_ms,
            label=meta.pop("label", None),
            loss=loss,
            meta=meta,
        )

    def _gesture_fields(self, path):
        """Metadata saved inside a gesture checkpoint (cached by mtime)."""
        from .gestures.model import _check_model_data

        mtime = os.path.getmtime(path)
        cached = self._gesture_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            data = torch.load(path, map_location="cpu", weights_only=True)
        except Exception as e:
            fields = dict(usable=False, problem=f"unreadable: {e}")
        else:
            problem = _check_model_data(data)
            recordings = data.get("recordings") or {}
            fields = dict(
                camera_uid=data.get("cam_uid"),
                created_ms=data.get("time_ms"),
                gestures=sorted(recordings),
                recordings={
                    g: os.path.basename(os.path.normpath(p))
                    for g, p in recordings.items()
                },
                usable=problem is None,
                problem=problem,
            )
        self._gesture_cache[path] = (mtime, fields)
        return fields

    def _gesture_info(self, path):
        meta = _read_meta(path)
        fields = self._gesture_fields(path)
        return ModelInfo(
            id=os.path.basename(path),
            kind="gesture",
            label=meta.pop("label", None),
            meta=meta,
            **fields,
        )

    def _info(self, kind, path):
        if kind == "tracking":
            return self._tracking_info(path)
        return self._gesture_info(path)

    def get(self, kind, model_id):
        with self._lock:
            return self._info(kind, self.path(kind, model_id))

    def list(self, kind, camera_uid=None):
        """Models of a kind, oldest first, optionally for one camera."""
        with self._lock:
            infos = [self._info(kind, p) for p in self._paths(kind)]
        if camera_uid:
            infos = [i for i in infos if i.camera_uid == camera_uid]
        return sorted(infos, key=lambda i: (i.created_ms or 0, i.id))

    def active(self, kind, camera_uid, settings=None):
        """
        The model a camera uses: the one chosen in the settings, else the
        newest made for the camera. Tracking calibrations made before the
        registry existed don't record their camera; as a last resort the
        newest of those is used (the previous behavior).
        """
        chosen = None
        if settings is not None:
            if kind == "tracking":
                chosen = settings.tracking.calibrations.get(camera_uid)
            else:
                chosen = settings.gestures.models.get(camera_uid)
        infos = [i for i in self.list(kind) if i.usable]
        if chosen:
            for info in infos:
                if info.id == chosen:
                    return info
            logger.warning("Active %s model not found: %s", kind, chosen)
        own = [i for i in infos if i.camera_uid == camera_uid]
        if own:
            return own[-1]
        if kind == "tracking":
            unknown = [i for i in infos if i.camera_uid is None]
            if unknown:
                return unknown[-1]
        return None

    # --- Writing ------------------------------------------------------------

    def register(self, kind, path, **meta):
        """
        Record metadata (e.g. camera_uid, label, settings) for a model that
        training has just written, and return its info.
        """
        folder = os.path.abspath(self.model_dir(kind))
        if os.path.dirname(os.path.abspath(path)) != folder:
            raise ValueError(f"Model is not in the {kind} directory: {path}")
        with self._lock:
            current = _read_meta(path)
            current.update({k: v for k, v in meta.items() if v is not None})
            _write_meta(path, current)
            return self._info(kind, path)

    def update(self, kind, model_id, label=None):
        """Change a model's label."""
        with self._lock:
            path = self.path(kind, model_id)
            meta = _read_meta(path)
            if label:
                meta["label"] = label
            else:
                meta.pop("label", None)
            _write_meta(path, meta)
            return self._info(kind, path)

    def delete(self, kind, model_id):
        with self._lock:
            path = self.path(kind, model_id)
            stem = os.path.splitext(path)[0]
            for p in (path, f"{stem}.json", f"{stem}.kwargs.json"):
                if os.path.exists(p):
                    os.remove(p)
            self._gesture_cache.pop(path, None)
