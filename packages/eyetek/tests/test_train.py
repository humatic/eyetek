"""Training the base gaze model, and measuring a model's accuracy."""

import json
import os

import numpy as np
import pytest
import torch

from eyetek import cli
from eyetek.model import Model, load_model
from eyetek.model.evaluate import evaluate_runs
from eyetek.model.intrinsics import NEUTRAL_SCREEN_EQN, embed_to_fov
from eyetek.model.run_data import load_runs
from eyetek.model.train import train_base_model


CAM_A = "aaaa000000000001"
CAM_B = "bbbb000000000002"
CAM_C = "cccc000000000003"


@pytest.fixture(autouse=True)
def cpu(monkeypatch):
    monkeypatch.setenv("EYETEK_DEVICE", "cpu")


def test_train_base_model_gives_each_camera_its_run(make_recording, tmp_path):
    rec = make_recording(
        "record_1", cameras={CAM_A: [54.4, 41.9], CAM_B: None}
    )
    out = tmp_path / "base.pt"
    details = train_base_model([rec], str(out), epochs=2, batch_size=200)
    assert details["path"] == str(out)
    assert out.is_file()
    assert (tmp_path / "base.kwargs.json").is_file()

    model, data = Model.load(str(out), device="cpu")
    assert data["epochs"] == 2
    assert not data["interrupted"]
    assert data["loss"] > 0 and data["val_loss"] > 0
    assert [r["camera_uid"] for r in data["runs"]] == [CAM_A, CAM_B]
    assert [r["rows"] for r in data["runs"]] == [234, 234]

    system = model.system
    run_a = system.run_id_for_camera(CAM_A)
    run_b = system.run_id_for_camera(CAM_B)
    assert [run_a, run_b] == [1, 2]  # 0 is the placeholder
    assert int(system.default_run_id) == 1  # the first run
    assert data["default_run_id"] == 1

    # Camera A's angle of view came from the recording and stays fixed;
    # camera B's is learned
    cam_a, cam_b = int(system.run_to_cam[run_a]), int(system.run_to_cam[run_b])
    assert (
        system.cam_fov_fixed[cam_a, 0] and not system.cam_fov_fixed[cam_b, 0]
    )
    fov_a = float(embed_to_fov(system.cam_fov.weight.detach()[cam_a, 0]))
    assert fov_a == pytest.approx(np.deg2rad(41.9), abs=1e-4)

    # Each run's own screen equation was trained, and nothing else's
    neutral = torch.tensor(NEUTRAL_SCREEN_EQN, dtype=torch.float32)
    weight = system.screen_eqn.weight.detach()
    assert not torch.equal(weight[run_a], neutral)
    assert not torch.equal(weight[run_b], neutral)
    assert not torch.equal(weight[run_a], weight[run_b])
    assert torch.equal(weight[0], neutral)
    assert torch.equal(weight[3:], neutral.expand(len(weight) - 3, -1))


def test_train_refuses_assumed_screen_density(make_recording, tmp_path):
    rec = make_recording("record_1", density_source="assumed")
    out = str(tmp_path / "m.pt")
    with pytest.raises(ValueError, match="assumed"):
        train_base_model([rec], out, epochs=1, batch_size=200)
    assert not os.path.exists(out)
    train_base_model(
        [rec], out, epochs=1, batch_size=200, allow_assumed_density=True
    )
    assert os.path.isfile(out)


def test_default_camera(make_recording, tmp_path):
    rec = make_recording("record_1", cameras={CAM_A: None, CAM_B: None})
    out = str(tmp_path / "m.pt")
    details = train_base_model(
        [rec], out, epochs=1, batch_size=200, default_camera="bbbb"
    )
    assert details["default_run_id"] == 2
    # A camera fixed to its screen is the default when none is named
    specs = {CAM_B: dict(fixed=True)}
    details = train_base_model(
        [rec], out, epochs=1, batch_size=200, camera_specs=specs
    )
    assert details["default_run_id"] == 2
    with pytest.raises(ValueError, match="isn't in the recordings"):
        train_base_model(
            [rec], out, epochs=1, batch_size=200, default_camera="zzzz"
        )


def test_evaluate_runs(make_recording, tmp_path):
    rec = make_recording("record_1", cameras={CAM_A: None, CAM_B: None})
    out = str(tmp_path / "base.pt")
    train_base_model([rec], out, epochs=1, batch_size=200)
    model = load_model(out, device="cpu")
    held_out = make_recording(
        "record_2", cameras={CAM_C: None}, created_ms=1_700_000_100_000
    )
    runs = load_runs(
        rec, held_out, exclude_moving=True, require_landmarks=True
    )
    results = evaluate_runs(model, runs, fused=True)
    assert [(r["camera_uid"], r["run_id"], r["trained"]) for r in results] == [
        (CAM_A, 1, True),
        (CAM_B, 2, True),
        (CAM_C, 3, False),  # the camera's run, seeded for it
    ]
    for r in results:
        assert r["rows"] == 234
        for key in (
            "loss",
            "dist_mean",
            "dist_median",
            "px_mean",
            "fused_mean",
        ):
            assert np.isfinite(r[key]) and r[key] >= 0
        assert r["px_mean"] == pytest.approx(r["dist_mean"] * 96 / 2.54)


def test_evaluate_older_calibrations_through_the_default_run(
    make_recording, tmp_path
):
    # As a calibration from before runs were routed per camera: its camera's
    # run was never trained, the default run was
    rec = make_recording("record_1", cameras={CAM_A: None, CAM_B: None})
    out = str(tmp_path / "base.pt")
    train_base_model([rec], out, epochs=1, batch_size=200)
    model = load_model(out, device="cpu")
    with torch.no_grad():
        model.system.screen_eqn.weight[1] = 0  # camera A's run
    model.system.set_default_run_id(2)
    runs = load_runs(rec, exclude_moving=True, require_landmarks=True)
    results = evaluate_runs(model, runs)
    assert [(r["camera_uid"], r["run_id"]) for r in results] == [
        (CAM_A, 2),
        (CAM_B, 2),
    ]


def test_cli_train_and_evaluate(make_recording, tmp_path, capsys):
    rec = make_recording("record_1")
    out = str(tmp_path / "base.pt")
    argv = ["train-tracking", rec, "-o", out, "--epochs", "1"]
    assert cli.main(argv + ["--batch-size", "200", "-q"]) == 0
    assert os.path.isfile(out)
    assert "Saved base model" in capsys.readouterr().out

    argv = ["evaluate-tracking", rec, "--model", out, "--json", "--fused"]
    assert cli.main(argv) == 0
    report = json.loads(capsys.readouterr().out)
    assert [r["camera_uid"] for r in report["runs"]] == ["abcdef0123456789"]
    assert report["total"]["rows"] == report["runs"][0]["rows"] == 234
    assert report["total"]["fused_mean"] == report["runs"][0]["fused_mean"]

    assert cli.main(["evaluate-tracking", rec, "--model", out]) == 0
    assert "record_1" in capsys.readouterr().out

    assert cli.main(["train-tracking", str(tmp_path / "nothing")]) == 1
    assert "Error" in capsys.readouterr().err
