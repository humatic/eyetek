import numpy as np
import rich  # noqa: F401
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
    density_source: str | None  # how ppcm was found (v3: "assumed" if not)
    raw: RawData | None
    timestamps: np.ndarray | None
    face_landmarks: np.ndarray | None
    face_blendshapes: np.ndarray | None
    face_transforms: np.ndarray | None
    target_origin: np.ndarray | None
    target_coord: np.ndarray | None
    target_vel: np.ndarray | None
    target_moving: np.ndarray | None  # to support V2


def _normalize_runs_v1(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 1

    # Create run UID from creation time
    data = raw_data.data
    created = data["time"] * 1000
    record_uid = str(created).zfill(32)  # pad time with zeros
    run_uid = record_uid
    assert len(run_uid) == 32

    # Convert simple label into UID of proper length
    cam_uid = create_camera_uid(id=data["camera_id"])

    # Pixels per centimeter
    ppcm = INCH_TO_CM * data["win_ppi"]
    win_w = data["win_w"]
    win_h = data["win_h"]

    targets, landmarks, blendshapes, transforms = zip(*data["data"])
    landmarks = np.stack(landmarks, 0).astype(np.float32)
    blendshapes = np.stack(blendshapes, 0).astype(np.float32)
    transforms = np.stack(transforms, 0).astype(np.float32)
    targets = np.asarray(targets, dtype=np.float32)
    targets *= np.array([[win_w, win_h]])  # from [0, 1] range to pixels

    return [
        RunData(
            run_uid=run_uid,
            camera_uid=cam_uid,
            record_uid=record_uid,
            created=created,
            ppcm=ppcm,
            density_source=None,
            raw=raw_data,
            timestamps=None,
            face_landmarks=landmarks,
            face_blendshapes=blendshapes,
            face_transforms=transforms,
            target_origin=None,
            target_coord=targets,
            target_vel=None,
            target_moving=None,
        )
    ]


def _normalize_runs_v2(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 2

    data = raw_data.data

    # Run UID should be a 32 character hex string (uuid4)
    record_uid = data["uid"]
    run_uid = record_uid
    assert len(run_uid) == 32

    # The platform ID produced by the camera thread is the closest
    # thing we currently have for uniquely identifying the camera
    cam_uid = create_camera_uid(id=data["meta"]["platform"]["id"])

    # Pixels per centimeter (the display's, as the Qt app read it)
    ppi = data["meta"]["screen"]["physicalDotsPerInch"]
    ppcm = INCH_TO_CM * ppi

    return [
        RunData(
            run_uid=run_uid,
            camera_uid=cam_uid,
            record_uid=record_uid,
            created=data["created"],
            ppcm=ppcm,
            density_source="display",
            raw=raw_data,
            timestamps=data["timestamps"],
            face_landmarks=data["landmarks"],
            face_blendshapes=data["blendshapes"],
            face_transforms=data["transforms"],
            target_origin=data["origins"],
            target_coord=data["targets"],
            target_vel=None,
            target_moving=data["moving"],
        )
    ]


def sync_ts(ts: np.ndarray, ts_recv: np.ndarray):
    """
    Signal/target data could have originated from another device on the
    network, potentially with an unsynchronized timestamp. Upon receipt,
    the local recorder adds its own timestamp which we can now use to
    remove the effect of any clock mismatch. The difference between
    the generation timestamp and the receipt timestamp should be approx
    the clock mismatch plus network latency. By taking the minimum diff
    across the entire data set, thereby minimizing the effect of network
    latency, we should be able to largely isolate the clock mismatch.
    We then add this estimate to the generation timestamp to compensate
    for the mismatch. Just to be consistent, we'll do this for all
    recordings, even those whose data originate from the same device.
    """
    diff = ts_recv - ts
    ts += np.min(diff)
    return ts


def _normalize_runs_v3(raw_data):
    assert isinstance(raw_data, RawData)
    assert raw_data.ver == 3

    cameras = raw_data.data["cameras"]
    targets = raw_data.data["targets"] or {}
    meta = raw_data.data["meta"]
    created = meta["time_ms"]
    record_uid = meta["uid"]
    assert len(record_uid) == 32

    # Pixels per centimeter, and where the figure came from (the web app
    # says "assumed" when it had to guess the display's density)
    screen = meta["extra"]["screen"]
    ppi = screen["physicalDotsPerInch"]
    ppcm = INCH_TO_CM * ppi
    density_source = screen.get("physicalDotsPerInchSource")

    runs = []
    for cam_uid, cam_data in cameras.items():
        # Create run_id by joining camera UID and record UID up to 32 chars
        run_uid = cam_uid[:16]
        run_uid += record_uid[: 32 - len(run_uid)]
        assert len(run_uid) == 32

        # Data needed by position inferencing model
        face_ts = cam_data.get("face_ts")
        face_landmarks = cam_data.get("face_landmarks")
        face_blendshapes = cam_data.get("face_blendshapes")
        face_transforms = cam_data.get("face_transforms")
        targ_ts = targets.get("target_ts")
        targ_ts_recv = targets.get("target_ts_recv")
        targ_origin = targets.get("target_origin")
        targ_coord = targets.get("target_coord")
        targ_vel = targets.get("target_vel")

        # Some data might not be available
        has_face = face_ts is not None
        has_targ = targ_ts is not None

        # Adjust target timestamp to account for possible clock mismatch
        if has_targ:
            targ_ts = sync_ts(targ_ts, targ_ts_recv)

        # Align target timestamps with those from other sources
        timestamps = None
        if has_targ and has_face:
            targ_idx, face_idx = align_timestamps(targ_ts, face_ts)
            timestamps = face_ts[face_idx]

            face_landmarks = face_landmarks[face_idx]
            face_blendshapes = face_blendshapes[face_idx]
            face_transforms = face_transforms[face_idx]

            # targ_ts = targ_ts[targ_idx]
            # targ_ts_recv = targ_ts_recv[targ_idx]
            targ_origin = targ_origin[targ_idx]
            targ_coord = targ_coord[targ_idx]
            targ_vel = targ_vel[targ_idx]

        elif has_targ:
            timestamps = targ_ts
        elif has_face:
            timestamps = face_ts

        # Convert velocity to moving boolean arr (moving along either axis)
        moving = np.any(np.abs(targ_vel) > 1e-12, axis=1) if has_targ else None

        runs.append(
            RunData(
                run_uid=run_uid,
                camera_uid=cam_uid,
                record_uid=record_uid,
                created=created,
                ppcm=ppcm,
                density_source=density_source,
                raw=raw_data,
                timestamps=timestamps,
                face_landmarks=face_landmarks,
                face_blendshapes=face_blendshapes,
                face_transforms=face_transforms,
                target_origin=targ_origin,
                target_coord=targ_coord,
                target_vel=targ_vel,
                target_moving=moving,
            )
        )

    return runs


def align_timestamps(targ_ts, input_ts, tol=200):
    """
    Each row of input data must be aligned with a corresponding target, but
    the timestamps for each do not correspond by default. We must find which
    target is currently active whenever a new row of input data comes in.
    Timestamps expected to be presorted.
    """
    assert targ_ts.ndim == input_ts.ndim == 1
    if not np.all(targ_ts[:-1] <= targ_ts[1:]):
        raise ValueError("Target timestamps not sorted")
    if not np.all(input_ts[:-1] <= input_ts[1:]):
        raise ValueError("Input timestamps not sorted")

    targ_idx = np.searchsorted(targ_ts, input_ts, side="right")
    face_idx = np.arange(len(input_ts))
    assert len(face_idx) == len(targ_idx)

    # Find corresponding index pairs
    targ_idx -= 1
    mask = targ_idx >= 0
    face_idx = face_idx[mask]
    targ_idx = targ_idx[mask]
    assert np.all(targ_ts[targ_idx] <= input_ts[face_idx])

    # Exclude pairs that exceed a given tolerance in milliseconds
    mask = (input_ts[face_idx] - targ_ts[targ_idx]) <= tol
    face_idx = face_idx[mask]
    targ_idx = targ_idx[mask]

    return targ_idx, face_idx


def normalize_runs(raw_data_arr):
    """
    Convert list of RawData objects to list of normalized RunData objects.
    """
    if not all(isinstance(raw, RawData) for raw in raw_data_arr):
        raise TypeError("List of RawData expected")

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


# The per-row arrays of a RunData (older formats lack some of them)
ROW_FIELDS = (
    "timestamps",
    "face_landmarks",
    "face_blendshapes",
    "face_transforms",
    "target_origin",
    "target_coord",
    "target_vel",
    "target_moving",
)


def mask_run_data(run_data: RunData, mask):
    """The RunData with only the rows the boolean mask keeps."""
    kwargs = run_data._asdict()
    for name in ROW_FIELDS:
        arr = kwargs[name]
        if arr is not None:
            assert len(arr) == len(mask)
            kwargs[name] = arr[mask]
    return RunData(**kwargs)


def exclude_moving_targets(data: RunData):
    """
    Filter out rows from RunData object that contain moving targets.
    """

    # Use the `moving` booleans to mask out moving targets
    mov = data.target_moving
    if mov is not None:
        data = mask_run_data(data, ~mov)

    return data


def load_runs(
    *paths,
    data_filter=None,
    exclude_moving=False,
    require_landmarks=False,
    camera_uids=None,
):
    """
    Scan one or more system paths for recordings, load and normalize the
    raw data, and return a list of unique RunData objects, oldest first.
    """

    # Load and normalize data into a list of RunData objects, oldest first
    raw_data_arr = load_raw_data(*paths)
    run_arr = normalize_runs(raw_data_arr)
    run_arr.sort(key=lambda run: (run.created, run.camera_uid))

    # Filter specific cameras
    if camera_uids is not None:
        if not (
            isinstance(camera_uids, (list, tuple, set))
            and all(isinstance(x, str) for x in camera_uids)
        ):
            raise TypeError("List of strings expected")
        run_arr = [run for run in run_arr if run.camera_uid in camera_uids]

    # Require that all data include landmarks
    if require_landmarks:
        run_arr = [run for run in run_arr if run.face_landmarks is not None]

    # Exclude moving targets (too noisy)
    if exclude_moving:
        run_arr = list(map(exclude_moving_targets, run_arr))

    # Custom data filter provided by caller
    if data_filter:
        # Filter can return None to omit run
        run_arr = list(filter(None, map(data_filter, run_arr)))
        if not all(isinstance(x, RunData) for x in run_arr):
            raise TypeError("RunData objects expected")

    return run_arr
