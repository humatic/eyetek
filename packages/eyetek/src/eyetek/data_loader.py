import json
import logging
import numpy as np
import os
import pickle
import re

# import rich
import typing

from os.path import join
from eyetek.common import np_load


logger = logging.getLogger(__name__)

RE_DATA_FILE = re.compile(r"record_(\d+)\.(pkl|npz)")

META_FILE_NAME = "record.json"


class RawData(typing.NamedTuple):
    data: dict
    path: str
    ver: int


def _load_raw_data_v1(path):

    # Meta info may exist in parent directory
    parent = os.path.dirname(path)
    with open(join(parent, "meta.json"), "r") as f:
        meta = json.load(f)

    # Read pickle file
    with open(path, "rb") as f:
        data = pickle.load(f)
    data.update(meta)

    return RawData(data=data, path=path, ver=1)


def _load_raw_data_v2(path):

    # Read numpy file
    data = dict(np.load(path, allow_pickle=False))

    # Enforce types
    data.update(
        {
            "uid": str(data["uid"]),
            "created": int(data["created"]),
            "meta": json.loads(str(data["meta"])),
        }
    )

    return RawData(data=data, path=path, ver=2)


def _load_raw_data_v3(path):

    # Read meta info from "record.json"
    with open(join(path, META_FILE_NAME), "r") as f:
        meta = json.load(f)

    # Get list of expected camera UIDs
    cameras_uids = [c["camera_uid"] for c in meta["cameras"]]

    # Load per-camera data
    cameras = {}
    for uid in cameras_uids:
        # Camera NPZ identified by 6 first chars of UID
        cam_path = join(path, f"camera_{uid[:6]}.npz")
        if os.path.isfile(cam_path):
            _data, _extra = np_load(cam_path)
            assert _extra is None
            cameras[uid] = _data
        else:
            logger.warning("%s not found", cam_path)

    # Load filtered position data (per-camera data fused together)
    fpos_path = join(path, "filtered_positions.npz")
    if os.path.isfile(fpos_path):
        positions, _extra = np_load(fpos_path)
        assert _extra is None
    else:
        positions = None

    # Load targets file (if any)
    targ_path = join(path, "targets.npz")
    if os.path.isfile(targ_path):
        targets, _extra = np_load(targ_path)
        assert _extra is None
    else:
        targets = None

    return RawData(
        data=dict(
            cameras=cameras,
            positions=positions,
            targets=targets,
            meta=meta,
        ),
        path=path,
        ver=3,
    )


def _sniff_version(path):
    if os.path.isfile(path):
        name = os.path.basename(path)
        m = RE_DATA_FILE.match(name)
        if m:
            ext = m.group(2)
            if ext == "pkl":
                return 1
            if ext == "npz":
                return 2
    elif os.path.isdir(path):
        if os.path.isfile(join(path, META_FILE_NAME)):
            return 3
    return None


def _normalize_paths(path_arr):
    assert isinstance(path_arr, (list, tuple))

    result = []
    for path in path_arr:
        if not os.path.exists(path):
            raise OSError(f"Path does not exist: {path}")
        ver = _sniff_version(path)
        if ver:
            # Path is a valid data format
            result.append((path, ver))
            continue
        elif os.path.isfile(path):
            # Path is a file but not a valid data format
            continue
        elif os.path.isdir(path):
            # Recurse through directory searching for valid files/folders
            for root, dirs, files in os.walk(path):
                # Check root folder
                ver = _sniff_version(root)
                if ver:
                    result.append((root, ver))
                    continue

                # Check files
                for f in files:
                    p = join(root, f)
                    ver = _sniff_version(p)
                    if ver:
                        result.append((p, ver))
                        continue

    # Remove duplicates and sort result
    result = sorted(set(result))

    return result


def load_raw_data(*paths):

    # Validate paths
    if not all(isinstance(p, str) for p in paths):
        raise TypeError("Path strings expected")
    if not all(os.path.exists(p) for p in paths):
        raise OSError("One or more paths do not exist")

    # Load all data into array
    loaders = {
        1: _load_raw_data_v1,
        2: _load_raw_data_v2,
        3: _load_raw_data_v3,
    }
    data = []
    for p, ver in _normalize_paths(paths):
        load = loaders[ver]
        data.append(load(p))

    return data
