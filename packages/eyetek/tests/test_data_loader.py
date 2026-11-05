import json

import numpy as np

from eyetek.common import np_save
from eyetek.data_loader import (
    META_FILE_NAME,
    _normalize_paths,
    _sniff_version,
    load_raw_data,
)


CAM = "abcdef0123456789"


def make_v3_record(path):
    """A minimal recording in the current (v3) folder format."""
    path.mkdir(parents=True)
    meta = dict(uid="u", cameras=[dict(camera_uid=CAM)], extra=None)
    (path / META_FILE_NAME).write_text(json.dumps(meta))
    np_save(path / f"camera_{CAM[:6]}.npz", frame_ts=np.arange(3))
    np_save(path / "filtered_positions.npz", pos_ts=np.arange(3))
    np_save(path / "targets.npz", target_ts=np.arange(2))
    return path


def test_sniff_version(tmp_path):
    (tmp_path / "record_1.pkl").touch()
    (tmp_path / "record_1.npz").touch()
    (tmp_path / "other.npz").touch()
    record = make_v3_record(tmp_path / "record_2")
    assert _sniff_version(str(tmp_path / "record_1.pkl")) == 1
    assert _sniff_version(str(tmp_path / "record_1.npz")) == 2
    assert _sniff_version(str(tmp_path / "other.npz")) is None
    assert _sniff_version(str(record)) == 3
    assert _sniff_version(str(tmp_path)) is None


def test_normalize_paths_finds_nested_records(tmp_path):
    a = make_v3_record(tmp_path / "x" / "record_1")
    b = make_v3_record(tmp_path / "y" / "z" / "record_2")
    found = _normalize_paths([str(tmp_path)])
    assert found == [(str(a), 3), (str(b), 3)]


def test_load_v3(tmp_path):
    record = make_v3_record(tmp_path / "record_1")
    [raw] = load_raw_data(str(record))
    assert raw.ver == 3
    assert raw.path == str(record)
    assert list(raw.data["cameras"]) == [CAM]
    np.testing.assert_array_equal(
        raw.data["cameras"][CAM]["frame_ts"], np.arange(3)
    )
    np.testing.assert_array_equal(
        raw.data["targets"]["target_ts"], np.arange(2)
    )
    assert raw.data["meta"]["uid"] == "u"


def test_v2_fixations_load_without_velocities(tmp_path):
    """v2 recordings mark moving targets but have no velocity arrays."""
    from eyetek.model.run_data import load_runs

    n = 6
    meta = dict(
        platform=dict(id="old laptop"),
        screen=dict(physicalDotsPerInch=100.0),
    )
    np.savez(
        tmp_path / "record_1.npz",
        uid="0" * 32,
        created=1000,
        meta=json.dumps(meta),
        timestamps=np.arange(n),
        targets=np.ones((n, 2)),
        origins=np.zeros((n, 2)),
        moving=np.array([False, True, False, True, False, False]),
        landmarks=np.zeros((n, 478, 3), np.float32),
        blendshapes=np.zeros((n, 52), np.float32),
        transforms=np.zeros((n, 4, 4), np.float32),
        image_dims=np.array([640, 480]),
    )
    [run] = load_runs(str(tmp_path), exclude_moving=True)
    assert run.density_source == "display"
    assert run.target_vel is None
    assert len(run.timestamps) == len(run.target_coord) == 4
    assert run.face_landmarks.shape == (4, 478, 3)
    assert not run.target_moving.any()
