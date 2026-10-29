"""
Characterization tests for the gaze model.

The golden file pins the base model's output for a fixed synthetic input, so
that refactors which accidentally change the math are caught. If a change to
the model is intentional, regenerate the file with:

    EYETEK_UPDATE_GOLDEN=1 uv run pytest packages/eyetek/tests/test_model.py
"""

import os
from pathlib import Path

import numpy as np
import pytest
import torch

from eyetek.assets import get_base_model_path
from eyetek.inference import InferenceProcessor
from eyetek.messages import LandmarkResultHeader
from eyetek.model import Model, load_model


GOLDEN = Path(__file__).parent / "data" / "base_model_golden.npz"
CAM = "0123456789abcdef"


def synthetic_input(n=4):
    """Face results resembling MediaPipe output (not a real face)."""
    rng = np.random.default_rng(0)
    landmarks = np.empty((n, 478, 3), np.float32)
    landmarks[..., :2] = rng.uniform(0.35, 0.65, (n, 478, 2))
    landmarks[..., 2] = rng.uniform(-0.05, 0.05, (n, 478))
    blendshapes = rng.uniform(0, 1, (n, 52)).astype(np.float32)
    transforms = np.tile(np.eye(4, dtype=np.float32), (n, 1, 1))
    transforms[:, :3, 3] = [
        [0, 0, -50],
        [2, -1, -45],
        [-3, 2, -60],
        [1, 1, -55],
    ]
    return landmarks, blendshapes, transforms


class CPUInferenceProcessor(InferenceProcessor):
    def load_model(self):
        return load_model(path=self._model_path, device="cpu")


def run_inference():
    proc = CPUInferenceProcessor(get_base_model_path())
    proc.initialize()
    landmarks, blendshapes, transforms = synthetic_input()
    inputs = [
        (
            LandmarkResultHeader(CAM, 1000 + i, "shm", 0, 0, 1),
            (landmarks[i], blendshapes[i], transforms[i]),
        )
        for i in range(len(landmarks))
    ]
    messages = proc(inputs)
    assert [m.timestamp for m in messages] == [1000, 1001, 1002, 1003]
    # [batch, (eye_l, eye_r, head), (screen 2, pos 3, ori 3, rel_ori 3)]
    return np.array(
        [
            [
                np.concatenate([p.screen, p.pos, p.ori, p.rel_ori])
                for p in (m.eye_l, m.eye_r, m.head)
            ]
            for m in messages
        ],
        dtype=np.float64,
    )


def test_base_model_matches_golden_output():
    output = run_inference()
    assert output.shape == (4, 3, 11)
    assert np.isfinite(output).all()
    if os.environ.get("EYETEK_UPDATE_GOLDEN"):
        GOLDEN.parent.mkdir(exist_ok=True)
        np.savez(GOLDEN, output=output)
        pytest.skip("golden file regenerated")
    expected = np.load(GOLDEN)["output"]
    np.testing.assert_allclose(output, expected, rtol=1e-4, atol=1e-3)


def test_model_save_load_roundtrip(tmp_path):
    model, data = Model.load(get_base_model_path(), device="cpu")
    path = tmp_path / "model.pt"
    model.save(path, save_json=True, note="x")
    assert (tmp_path / "model.kwargs.json").is_file()
    loaded, data = Model.load(path, device="cpu")
    assert data == {"note": "x"}
    for (k1, v1), (k2, v2) in zip(
        model.state_dict().items(), loaded.state_dict().items()
    ):
        assert k1 == k2
        assert torch.equal(v1, v2)


def test_camera_specs_come_from_recordings():
    from types import SimpleNamespace

    from eyetek.model.intrinsics import camera_specs_of

    fov = dict(resolution=[640, 480], degrees=[54.4, 41.9], source="manual")
    system = dict(
        cameras=dict(
            cam1=dict(fov=fov, built_in=True),
            cam2=dict(fov=None, built_in=None),
        )
    )

    def run(camera_uid, meta):
        raw = SimpleNamespace(data=dict(meta=meta))
        return SimpleNamespace(camera_uid=camera_uid, raw=raw)

    runs = [
        run("cam1", dict(system=system)),
        run("cam2", dict(system=system)),
        run("cam3", dict()),  # recorded before system blocks
    ]
    assert camera_specs_of(runs) == dict(
        cam1={"fov": {"640x480": [54.4, 41.9]}, "fixed": True},
        cam2={},
    )
