"""Calibration error maps, and weighting several cameras' estimates by them."""

import os
import shutil

import numpy as np
import pytest

from eyetek import error_maps as error_maps_module
from eyetek.error_maps import (
    META_KEY,
    ErrorMap,
    calibration_error_map,
    camera_errors,
)
from eyetek.inference import FuseCoordinateStreams, RawPositionAggregator
from eyetek.messages import RawPosition, RawPositionPart
from eyetek.registry import ModelRegistry


def a_map(tl, tr, bl, br):
    """A map with every part's errors at the corners (TL, TR, BL, BR)."""
    corners = [[10, 5], [50, 5], [10, 30], [50, 30]]
    errors = [tl, tr, bl, br]
    return dict(
        version=1,
        corners=corners,
        rms={part: list(errors) for part in ("eye_l", "eye_r", "head")},
    )


def test_bilinear_between_the_corners_clamped_beyond():
    m = ErrorMap(a_map(1, 2, 3, 4))
    assert m.error("eye_l", (10, 5)) == pytest.approx(1)
    assert m.error("eye_l", (50, 30)) == pytest.approx(4)
    assert m.error("head", (30, 17.5)) == pytest.approx(2.5)  # the middle
    assert m.error("eye_r", (30, 5)) == pytest.approx(1.5)  # the top edge
    # Beyond the corners: the nearest edge's
    assert m.error("eye_l", (-100, 5)) == pytest.approx(1)
    assert m.error("eye_l", (200, 100)) == pytest.approx(4)
    assert m.error("eye_l", (30, -50)) == pytest.approx(1.5)


def test_cameras_without_a_map_count_as_middling():
    errors = camera_errors(dict(a=a_map(1, 1, 1, 1), b=a_map(5, 5, 5, 5)))
    assert errors("a", "eye_l", (0, 0)) == pytest.approx(1)
    assert errors("c", "eye_l", (0, 0)) == pytest.approx(3)
    assert camera_errors({}) is None and camera_errors(None) is None


def test_fusion_leans_on_the_camera_that_sees_best_there():
    # Camera a is accurate on the left, b on the right; they disagree by
    # 4 cm, and are equally steady
    errors = camera_errors(dict(a=a_map(1, 8, 1, 8), b=a_map(8, 1, 8, 1)))

    def fused_at(x, error):
        fuse = FuseCoordinateStreams(error=error)
        for t in range(0, 1000, 33):
            fuse("a", t, (x - 2, 17.0))
            coord, var = fuse("b", t + 1, (x + 2, 17.0))
        return coord, var

    plain, plain_var = fused_at(12, None)
    left, left_var = fused_at(12, lambda cam, xy: errors(cam, "eye_l", xy))
    right, _ = fused_at(48, lambda cam, xy: errors(cam, "eye_l", xy))
    assert abs(plain[0] - 12) < 0.5  # an even mix
    assert left[0] < 11  # mostly a's
    assert right[0] > 49  # mostly b's
    # The variance passed on to mixing the parts is the jitter's alone
    np.testing.assert_allclose(left_var, plain_var)


def test_aggregator_takes_error_maps():
    maps = dict(a=a_map(1, 1, 1, 1), b=a_map(9, 9, 9, 9))
    zero = (0.0, 0.0, 0.0)

    def run(error_maps):
        agg = RawPositionAggregator(
            mixer_kwargs=dict(weights=[1, 1, 0]), error_maps=error_maps
        )
        for t in range(0, 1000, 33):
            for cam, x in (("a", 20.0), ("b", 30.0)):
                part = RawPositionPart(screen=(x, 15.0), pos=zero, ori=zero,
                                       rel_ori=zero)  # fmt: skip
                out = agg(RawPosition(cam, t, part, part, part))
        return out.mixed_pos[0]

    assert 23 < run(None) < 27
    assert run(maps) < 21


def test_a_calibrations_map_is_worked_out_once(make_recording, tmp_path,
                                               monkeypatch):  # fmt: skip
    from eyetek.model.train import train_base_model

    monkeypatch.setenv("EYETEK_DEVICE", "cpu")
    uid = "abcdef0123456789"
    registry = ModelRegistry(str(tmp_path / "calib"), str(tmp_path / "g"))
    calib = registry.model_dir("tracking")
    # A calibration-like recording of the four corners, and a model for it
    corners = [(96, 96), (1824, 96), (1824, 984), (96, 984)]
    recording = make_recording(os.path.join("calib", "record_1"), grid=corners)
    model_path = os.path.join(calib, "model_1_0100.pt")
    train_base_model([recording], model_path, epochs=1, batch_size=200)
    registry.register(
        "tracking", model_path, camera_uid=uid, recording="record_1",
        settings=dict(dwell_time=2.5),
    )  # fmt: skip

    data = calibration_error_map(registry, "model_1_0100.pt")
    assert data["version"] == 1
    corners_cm = np.array(data["corners"])
    np.testing.assert_allclose(
        np.sort(corners_cm[:, 0]), np.array([96, 96, 1824, 1824]) / (96 / 2.54)
    )
    for part in ("eye_l", "eye_r", "head"):
        assert len(data["rms"][part]) == 4
        assert all(np.isfinite(v) and v > 0 for v in data["rms"][part])
    # Kept with the calibration's metadata, and read from there next time
    meta = registry.get("tracking", "model_1_0100.pt").meta
    assert meta[META_KEY] == data

    def fail(*args, **kwargs):
        raise AssertionError("worked out again")

    monkeypatch.setattr(error_maps_module, "compute_error_map", fail)
    assert calibration_error_map(registry, "model_1_0100.pt") == data
    # None for a calibration whose recording is gone, or no calibration
    other = os.path.join(calib, "model_2_0100.pt")
    shutil.copy(model_path, other)
    registry.register("tracking", other, camera_uid=uid, recording="gone")
    assert calibration_error_map(registry, "model_2_0100.pt") is None
    assert calibration_error_map(registry, "nope.pt") is None
