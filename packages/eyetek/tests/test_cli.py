import json
import os

import pytest

from eyetek import cli
from eyetek.camera import CameraInfo


def test_version(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert capsys.readouterr().out.strip()


def test_no_command_prints_help(capsys):
    assert cli.main([]) == 2
    assert "serve" in capsys.readouterr().out


def test_openapi(tmp_path):
    path = tmp_path / "openapi.json"
    assert cli.main(["openapi", "-o", str(path)]) == 0
    schema = json.loads(path.read_text())
    assert schema["info"]["version"] == "1"
    assert "/api/v1/status" in schema["paths"]


def test_models_json_empty(capsys):
    assert cli.main(["models", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_models_marks_those_any_profile_uses(capsys):
    from eyetek.common import get_calib_dir
    from eyetek.settings import SettingsStore

    for name in ("model_1_0100.pt", "model_2_0200.pt"):
        open(os.path.join(get_calib_dir(), name), "wb").close()
    store = SettingsStore()
    store.create_profile("Alex")
    store.set_active_calibration("cam1", "model_2_0200.pt", "alex")
    assert cli.main(["models", "tracking"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line[0] for line in lines] == [" ", "*"]
    assert "model_2_0200.pt" in lines[1]


def test_cameras(capsys, monkeypatch):
    camera = CameraInfo(0, "Cam", 200, "V4L2", "/dev/video0", 1, 2, "p", "ab")
    monkeypatch.setattr("eyetek.camera.list_opencv_cameras", lambda: [camera])
    assert cli.main(["cameras"]) == 0
    assert "0: Cam [V4L2] ab" in capsys.readouterr().out
    monkeypatch.setattr("eyetek.camera.list_opencv_cameras", lambda: [])
    assert cli.main(["cameras"]) == 1


def test_status_without_server(capsys):
    assert cli.main(["status", "--url", "http://127.0.0.1:9"]) == 1
    assert "Can't reach Eyetek" in capsys.readouterr().err


def test_serve_arguments():
    args = cli.get_parser().parse_args(
        ["serve", "--port", "9000", "--public", "--token", "x", "--start"]
    )
    assert args.profile is None
    assert (args.port, args.public, args.token, args.start) == (
        9000,
        True,
        "x",
        True,
    )


def test_delegated_tools_receive_their_arguments(monkeypatch):
    import sys

    seen = {}

    def fake_main():
        seen["argv"] = list(sys.argv)
        return 0

    monkeypatch.setattr("eyetek.gestures.train.main", fake_main)
    assert cli.main(["train-gestures", "abc", "--out", "x.pt"]) == 0
    assert seen["argv"] == ["eyetek train-gestures", "abc", "--out", "x.pt"]


def test_delegated_tools_receive_leading_options(monkeypatch):
    import sys
    import types

    seen = {}

    def fake_main():
        seen["argv"] = list(sys.argv)
        return 0

    # A stand-in module: importing the real Qt app needs system graphics
    # libraries (e.g. libEGL) that CI runners don't have
    fake_gui = types.SimpleNamespace(main=fake_main)
    monkeypatch.setitem(sys.modules, "eyetek_demo.gui", fake_gui)
    assert cli.main(["demo", "-v", "--plugins", "a.B"]) == 0
    assert seen["argv"] == ["eyetek demo", "-v", "--plugins", "a.B"]
