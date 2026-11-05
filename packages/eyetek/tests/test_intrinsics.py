"""
The gaze model's run and camera bookkeeping: each recording's camera is a
run, with its own screen geometry, that the camera's frames go through.
"""

import numpy as np
import pytest
import torch

from eyetek.camera import create_camera_uid
from eyetek.model.intrinsics import (
    NEUTRAL_SCREEN_EQN,
    SystemIntrinsics,
    embed_to_fov,
    merge_camera_specs,
)
from eyetek.model.run_data import RunData


CAM_A = "a" * 16
CAM_B = "b" * 16
NEUTRAL = torch.tensor(NEUTRAL_SCREEN_EQN, dtype=torch.float32)


def run(run_uid, camera_uid):
    """A RunData with only what registration needs."""
    fields = {name: None for name in RunData._fields}
    fields.update(
        run_uid=run_uid,
        camera_uid=camera_uid,
        record_uid=run_uid,
        created=0,
        ppcm=1.0,
    )
    return RunData(**fields)


def fov_degrees(system, cam_id):
    fov = embed_to_fov(system.cam_fov.weight.detach()[cam_id, 0])
    return np.rad2deg(float(fov))


def test_runs_are_registered_per_camera():
    system = SystemIntrinsics(max_runs=8, max_cams=4)
    ids = system.configure(
        [run("1" * 32, CAM_A), run("2" * 32, CAM_B), run("3" * 32, CAM_A)]
    )
    assert ids == [(1, 1), (2, 2), (3, 1)]  # index 0 is the placeholder
    assert system.run_ids_of_camera(CAM_A) == [1, 3]
    assert system.run_id_for_camera(CAM_A) == 3
    assert system.run_id_for_camera(CAM_B) == 2
    assert system.run_id_for_camera("c" * 16) is None
    assert system.run_ids_of_camera("c" * 16) == []
    # Every new run starts from the neutral screen equation
    for run_id in (1, 2, 3):
        assert torch.equal(system.screen_eqn.weight[run_id], NEUTRAL)
        assert system.run_to_screen[run_id] == run_id
    # Registering again changes nothing
    assert system.configure([run("2" * 32, CAM_B)]) == [(2, 2)]


def test_specs_fix_angles_of_view_and_share_fixed_cameras_screens():
    system = SystemIntrinsics(max_runs=8, max_cams=4)
    specs = {CAM_A: dict(fov={"640x480": [55.4, 43.1]}, fixed=True)}
    ids = system.configure(
        [run("1" * 32, CAM_A), run("2" * 32, CAM_A), run("3" * 32, CAM_B)],
        camera_specs=specs,
    )
    assert ids == [(1, 1), (2, 1), (3, 2)]
    assert system.cam_fov_fixed[1, 0]
    assert fov_degrees(system, 1) == pytest.approx(43.1, abs=0.01)
    assert not system.cam_fov_fixed[2, 0]
    assert fov_degrees(system, 2) == pytest.approx(60, abs=0.01)  # learned
    # A fixed camera's runs share its first run's screen equation
    assert system.run_to_screen.tolist()[1:4] == [1, 1, 3]


def test_aliases_name_the_same_camera():
    # Older recordings identify the camera by a platform string, which
    # changed between OS upgrades: a spec can list the strings as aliases
    system = SystemIntrinsics(max_runs=8, max_cams=4)
    specs = {"laptop cam": dict(aliases=["laptop cam (kernel 6.8)"])}
    ids = system.configure(
        [
            run("1" * 32, create_camera_uid(id="laptop cam (kernel 6.8)")),
            run("2" * 32, create_camera_uid(id="laptop cam")),
        ],
        camera_specs=specs,
    )
    assert ids == [(1, 1), (2, 1)]


def test_merge_camera_specs():
    recorded = {CAM_A: dict(fov={"640x480": [1, 2]}, fixed=False)}
    given = {CAM_A: dict(fov={"1280x720": [3, 4]}, fixed=True)}
    assert merge_camera_specs(recorded, given, None) == {
        CAM_A.zfill(64): dict(
            fov={"640x480": [1, 2], "1280x720": [3, 4]}, fixed=True
        )
    }


def test_resolve_camera_run():
    system = SystemIntrinsics(max_runs=8, max_cams=4)
    system.configure([run("1" * 32, CAM_A)])
    assert system.resolve_camera_run(CAM_A) == 1

    # An unknown camera gets a run seeded for it, once, with its angle of
    # view from the spec
    run_id = system.resolve_camera_run(
        CAM_B, spec=dict(fov={"640x480": [50, 40]})
    )
    assert run_id == 2
    assert system.run_id_for_camera(CAM_B) == 2
    assert system.resolve_camera_run(CAM_B) == 2
    assert torch.equal(system.screen_eqn.weight[2], NEUTRAL)
    assert system.cam_fov_fixed[2, 0]
    assert fov_degrees(system, 2) == pytest.approx(40, abs=0.01)

    # A camera whose run was never trained (a calibration from before runs
    # were routed per camera) goes through the default run, as it did then
    with torch.no_grad():
        system.screen_eqn.weight[1] = 0
    system.set_default_run_id(2)
    assert system.is_untrained_run(1)
    assert system.resolve_camera_run(CAM_A) == 2
