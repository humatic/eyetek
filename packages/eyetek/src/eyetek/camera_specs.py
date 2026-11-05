"""
What's known about cameras, in the form the gaze model takes (see
SystemIntrinsics.configure): per camera UID, the angles of view per frame
size ("fov": {"640x480": [horizontal, vertical]} in degrees) and whether
the camera is fixed to the screen ("fixed"). Imported by the settings
side and the model side alike, so it depends on neither.
"""


def camera_spec_from_info(info):
    """
    A camera's spec from what a recording's system block (or the
    settings' system_info) says about it. Only what's known is included.
    """
    spec = {}
    if info.get("fov"):
        width, height = info["fov"]["resolution"]
        spec["fov"] = {f"{width}x{height}": list(info["fov"]["degrees"])}
    if info.get("built_in") is not None:
        spec["fixed"] = bool(info["built_in"])
    return spec


def camera_specs_from_system(system):
    """The specs of the cameras a system block says anything about."""
    specs = {}
    for uid, info in (system.get("cameras") or {}).items():
        spec = camera_spec_from_info(info or {})
        if spec:
            specs[uid] = spec
    return specs
