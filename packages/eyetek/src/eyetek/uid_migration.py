"""
Moving data from cameras' former UIDs to their present ones.

On Linux, camera UIDs used to hash the camera's /dev/videoN path, whose
number follows the order cameras appear in; they now hash its USB port
(see camera.linux_port_identity). So each Linux camera's UID changes once,
and whatever was stored under its former UIDs (settings, calibrations,
gesture models, recordings) is renamed to the present one the first time
the camera is seen. A former UID can be any the camera had at any device
number (camera.legacy_camera_uids): it's claimed by a connected camera
only if no other connected camera could have had it, unless it's the one
the camera has at its present device number.
"""

import json
import logging
import os

from .camera import legacy_camera_uids


logger = logging.getLogger(__name__)


RECORDING_META = "record.json"


def find_renames(cameras, instance_uid):
    """
    {former UID: present UID} for the connected cameras (CameraInfo list):
    see the module docstring.
    """
    owners = {}  # former UID -> present UIDs of the cameras that could own it
    at_present_path = {}  # former UID -> present UID
    for camera in cameras:
        former = legacy_camera_uids(camera, instance_uid)
        for uid in former:
            owners.setdefault(uid, set()).add(camera.camera_uid)
        if former:
            at_present_path[next(iter(former))] = camera.camera_uid
    present = {camera.camera_uid for camera in cameras}
    renames = {}
    for old, news in owners.items():
        if old in present:
            continue  # another connected camera's UID now
        if old in at_present_path:
            renames[old] = at_present_path[old]
        elif len(news) == 1:
            renames[old] = next(iter(news))
    return renames


def _replace(value, renames):
    """A JSON value with every string (and key) that's a former UID renamed."""
    if isinstance(value, dict):
        return {
            renames.get(k, k): _replace(v, renames) for k, v in value.items()
        }
    if isinstance(value, list):
        return [_replace(v, renames) for v in value]
    if isinstance(value, str):
        return renames.get(value, value)
    return value


def _write_json(path, data):
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def rename_in_recording(folder, renames):
    """
    Rename former UIDs in a recording folder: its record.json, and its
    per-camera files (camera_<first 6 of the UID>.*). Returns whether it
    changed.
    """
    meta_path = os.path.join(folder, RECORDING_META)
    try:
        with open(meta_path) as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return False
    cameras = {c.get("camera_uid") for c in meta.get("cameras") or []}
    found = {old: new for old, new in renames.items() if old in cameras}
    if not found:
        return False
    for old, new in found.items():
        for name in os.listdir(folder):
            stem, ext = os.path.splitext(name)
            if stem == f"camera_{old[:6]}":
                os.replace(
                    os.path.join(folder, name),
                    os.path.join(folder, f"camera_{new[:6]}{ext}"),
                )
    _write_json(meta_path, _replace(meta, found))
    return True


def _save_torch(path, data):
    import torch

    tmp = f"{path}.tmp"
    torch.save(data, tmp)
    os.replace(tmp, path)


def rename_in_tracking_model(path, renames):
    """
    Rename former UIDs in a tracking model's camera registry, so that each
    camera's frames still go through its runs. Returns whether it changed.
    """
    import torch

    from .model.intrinsics import _validate_cam_uid

    data = torch.load(path, map_location="cpu", weights_only=True)
    registry = data.get("model", {}).get("system._cam_registry")
    if registry is None:
        return False
    changed = False
    for old, new in renames.items():
        old_row = torch.tensor(list(bytes.fromhex(_validate_cam_uid(old))))
        new_row = torch.tensor(list(bytes.fromhex(_validate_cam_uid(new))))
        rows = torch.all(registry == old_row.to(registry.dtype), dim=1)
        if rows.any():
            registry[rows] = new_row.to(registry.dtype)
            changed = True
    if changed:
        _save_torch(path, data)
    return changed


def rename_in_gesture_model(path, renames):
    """Rename a gesture model's camera, if a former UID. Whether it did."""
    import torch

    data = torch.load(path, map_location="cpu", weights_only=True)
    old = data.get("cam_uid")
    if old not in renames:
        return False
    data["cam_uid"] = renames[old]
    _save_torch(path, data)
    return True


def migrate_camera_uids(renames, settings, registry, recording_dirs):
    """
    Rename former camera UIDs, {old: new}, wherever they're stored: the
    settings of every profile (SettingsStore), the registry's tracking
    calibrations (metadata and model) and gesture models, and the
    recordings in `recording_dirs`. Each part that fails is logged and
    skipped. Returns how many things changed.
    """
    if not renames:
        return 0
    changed = 0

    def attempt(what, rename, *args):
        nonlocal changed
        try:
            if rename(*args, renames):
                changed += 1
                logger.info("Renamed camera UIDs in %s", what)
        except Exception:
            logger.exception("Couldn't rename camera UIDs in %s", what)

    def settings_profiles(renames):
        return settings.rename_cameras(renames)

    attempt("the settings", settings_profiles)

    for info in registry.list("tracking"):
        path = registry.path("tracking", info.id)
        if info.camera_uid in renames:

            def meta(path, renames, info=info):
                registry.register(
                    "tracking", path, camera_uid=renames[info.camera_uid]
                )
                return True

            attempt(f"{info.id}'s metadata", meta, path)
        attempt(info.id, rename_in_tracking_model, path)

    for info in registry.list("gesture"):
        path = registry.path("gesture", info.id)
        attempt(info.id, rename_in_gesture_model, path)

    for folder in recording_dirs:
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if os.path.isdir(path):
                attempt(path, rename_in_recording, path)

    return changed
