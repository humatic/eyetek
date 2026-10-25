import pytest


@pytest.fixture(autouse=True)
def app_dir(tmp_path, monkeypatch):
    """
    Point the Eyetek app directory at a temporary folder so that tests never
    read or write the user's real data (calibrations, recordings, instance
    id). EYETEK_HOME covers every platform; the home directory variables are
    redirected too, for tests that unset it.
    """
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("EYETEK_HOME", str(home / "eyetek"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home
