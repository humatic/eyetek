import os

import pytest

# Qt without a display, for the window tests (CI sets it too)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def app_dir(tmp_path, monkeypatch):
    """Eyetek's data folder, and the login items' folders, in tmp_path."""
    home = tmp_path / "eyetek"
    monkeypatch.setenv("EYETEK_HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("EYETEK_LAUNCHER", raising=False)
    return home
