import numpy as np
import typing

from ..camera import create_camera_uid
from ..data_loader import load_raw_data, RawData


INCH_TO_CM = 1 / 2.54


class RunData(typing.NamedTuple):
    run_uid: str
    camera_uid: str
    record_uid: str
    created: int
    ppcm: float  # pixels per centimeter
    face_ts: np.ndarray | None
    face_landmarks: np.ndarray | None
    face_blendshapes: np.ndarray | None
    face_transforms: np.ndarray | None
    target_ts: np.ndarray | None
    target_origin: np.ndarray | None
    target_coord: np.ndarray | None
    target_vel: np.ndarray | None
    target_moving: np.ndarray | None  # to support V2


def _normalize_runs_v1(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 1

    # Create run UID from creation time
    data = raw_data.data
    created = data['time'] * 1000
    record_uid = str(created).zfill(32)  # pad time with zeros
    run_uid = record_uid
    assert len(run_uid) == 32

    # Convert simple label into UID of proper length
    cam_uid = create_camera_uid(id=data['camera_id'])

    # Pixels per centimeter
    ppcm = INCH_TO_CM * data['win_ppi']
    win_w = data['win_w']
    win_h = data['win_h']

    targets, landmarks, blendshapes, transforms = zip(*data['data'])
    landmarks = np.stack(landmarks, 0).astype(np.float32)
    blendshapes = np.stack(blendshapes, 0).astype(np.float32)
    transforms = np.stack(transforms, 0).astype(np.float32)
    targets = np.asarray(targets, dtype=np.float32)
    targets *= np.array([[win_w, win_h]])  # from [0, 1] range to pixels

    return [RunData(
        run_uid=run_uid,
        camera_uid=cam_uid,
        record_uid=record_uid,
        created=created,
        ppcm=ppcm,
        face_ts=None,
        face_landmarks=landmarks,
        face_blendshapes=blendshapes,
        face_transforms=transforms,
        target_ts=None,
        target_origin=None,
        target_coord=targets,
        target_vel=None,
        target_moving=None,
        )]


def _normalize_runs_v2(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 2

    data = raw_data.data

    # Run UID should be a 32 character hex string (uuid4)
    record_uid = data['uid']
    run_uid = record_uid
    assert len(run_uid) == 32

    # The platform ID produced by the camera thread is the closest
    # thing we currently have for uniquely identifying the camera
    cam_uid = create_camera_uid(id=data['meta']['platform']['id'])

    # Pixels per centimeter
    ppi = data['meta']['screen']['physicalDotsPerInch']
    ppcm = INCH_TO_CM * ppi

    return [RunData(
        run_uid=run_uid,
        camera_uid=cam_uid,
        record_uid=record_uid,
        created=data['created'],
        ppcm=ppcm,
        face_ts=data['timestamps'],
        face_landmarks=data['landmarks'],
        face_blendshapes=data['blendshapes'],
        face_transforms=data['transforms'],
        target_ts=data['timestamps'],
        target_origin=data['origins'],
        target_coord=data['targets'],
        target_vel=None,
        target_moving=data['moving'],
        )]


def _normalize_runs_v3(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 3

    cameras = raw_data.data['cameras']
    targets = raw_data.data['targets']
    meta = raw_data.data['meta']
    created = meta['time_ms']
    record_uid = meta['uid']
    assert len(record_uid) == 32

    # Pixels per centimeter
    ppi = meta['extra']['screen']['physicalDotsPerInch']
    ppcm = INCH_TO_CM * ppi

    runs = []
    for cam_uid, cam_data in cameras.items():

        # Create run_id by joining camera UID and record UID up to 32 chars
        run_uid = cam_uid[:16]
        run_uid += record_uid[:32-len(run_uid)]
        assert len(run_uid) == 32

        # Convert velocity to moving boolean arr
        moving = None
        if targets.get('target_vel') is not None:
            vel = targets['target_vel']
            moving = np.all(vel > 1e-12, axis=1)

        runs.append(RunData(
            run_uid=run_uid,
            camera_uid=cam_uid,
            record_uid=record_uid,
            created=created,
            ppcm=ppcm,
            face_ts=cam_data.get('face_ts'),
            face_landmarks=cam_data.get('face_landmarks'),
            face_blendshapes=cam_data.get('face_blendshapes'),
            face_transforms=cam_data.get('face_transforms'),
            target_ts=targets.get('target_ts'),
            target_origin=targets.get('target_origin'),
            target_coord=targets.get('target_coord'),
            target_vel=targets.get('target_vel'),
            target_moving=moving,
            ))

    return runs


def normalize_runs(raw_data_arr):
    """
    Convert list of RawData objects to list of normalized RunData objects.
    """
    if not all(isinstance(raw, RawData) for raw in raw_data_arr):
        raise TypeError('List of RawData expected')

    methods = {
        1: _normalize_runs_v1,
        2: _normalize_runs_v2,
        3: _normalize_runs_v3,
        }
    runs = []
    for raw in raw_data_arr:
        normalize = methods[raw.ver]
        runs += normalize(raw)

    return runs


def load_runs(*paths, data_filter=None):
    """
    Scan one or more system paths for recordings, load and normalize the
    raw data, and return a list of unique RunData objects.
    """
    raw_data_arr = load_raw_data(*paths)
    run_arr = normalize_runs(raw_data_arr)
    if data_filter:
        assert isinstance(run_arr, list)
        run_arr = list(filter(data_filter, run_arr))
    return run_arr
