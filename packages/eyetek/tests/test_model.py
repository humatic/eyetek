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

# A camera the base model was trained on (the laptop's built-in one), so
# that the golden output pins its learned geometry; and one it wasn't
CAM = "e607f4b28e3b00fe38b60b04c849e78aee4a928e8e73fda9c2207f85f6451406"
UNKNOWN_CAM = "0123456789abcdef"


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
    def load_model(self, path):
        return load_model(path=path, device="cpu")


def run_inference(camera=CAM, proc=None):
    if proc is None:
        proc = CPUInferenceProcessor(get_base_model_path())
        proc.initialize()
    landmarks, blendshapes, transforms = synthetic_input()
    inputs = [
        (
            LandmarkResultHeader(camera, 1000 + i, "shm", 0, 0, 1),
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


def test_cameras_go_through_their_own_runs():
    proc = CPUInferenceProcessor(get_base_model_path(), cameras=[CAM])
    proc.initialize()
    system = proc.model_for(CAM).system
    assert proc.run_id_for(CAM) == 6  # the camera's newest run
    assert system.run_to_screen[6] == 0  # shares the first one's screen

    # An unknown camera gets a run seeded for it when its frames arrive,
    # with its angle of view from the specs when known
    assert system.run_id_for_camera(UNKNOWN_CAM) is None
    known = run_inference(CAM, proc)
    unknown = run_inference(UNKNOWN_CAM, proc)
    run_id = proc.run_id_for(UNKNOWN_CAM)
    assert run_id == system.run_id_for_camera(UNKNOWN_CAM) == 13
    assert np.isfinite(unknown).all()
    assert not np.allclose(known[:, :, :2], unknown[:, :, :2])
    assert not system.cam_fov_fixed[system.run_to_cam[run_id], 0]

    spec = dict(fov={"640x480": [50.0, 40.0]})
    proc = CPUInferenceProcessor(
        get_base_model_path(),
        cameras=["ab" * 8],
        camera_specs={"ab" * 8: spec},
    )
    proc.initialize()
    system = proc.model_for("ab" * 8).system
    assert system.cam_fov_fixed[
        system.run_to_cam[proc.run_id_for("ab" * 8)], 0
    ]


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


def test_cameras_can_have_their_own_models(tmp_path):
    # Two cameras, one with a calibration of its own (a copy of the base
    # model with a different default run), batched in one call
    model, _ = Model.load(get_base_model_path(), device="cpu")
    model.system.set_default_run_id(12)  # the C615's last run
    own = str(tmp_path / "own.pt")
    model.save(own)
    other = "cd" * 8
    proc = CPUInferenceProcessor(
        get_base_model_path(),
        cameras=[CAM, other],
        model_paths={other: own},
    )
    proc.initialize()
    assert proc.model_for(CAM) is not proc.model_for(other)
    assert proc.model_for(CAM) is proc.model_for(UNKNOWN_CAM)  # the default

    landmarks, blendshapes, transforms = synthetic_input()
    inputs = [
        (
            LandmarkResultHeader(camera, 1000 + i, "shm", 0, 0, 1),
            (landmarks[i], blendshapes[i], transforms[i]),
        )
        for i, camera in enumerate([CAM, other, CAM, other])
    ]
    messages = proc(inputs)
    assert [m.camera for m in messages] == [CAM, other, CAM, other]
    assert [m.timestamp for m in messages] == [1000, 1001, 1002, 1003]
    # Each camera's frames went through its own model: the same as alone
    alone = proc([inputs[1]])[0]
    assert alone.eye_l.screen == messages[1].eye_l.screen
    known = run_inference(CAM, proc)
    assert np.allclose(known[0, 0, :2], messages[0].eye_l.screen)
