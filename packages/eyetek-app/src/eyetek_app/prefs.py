"""
The app's own choices, kept next to Eyetek's data (app.json): whether
Eyetek Mouse runs. Whether the app starts at login is the system's to say
(see autostart), so it isn't kept here.
"""

import json
import logging
import os

from dataclasses import asdict, dataclass, fields

from eyetek.common.system import get_app_dir, get_app_subdir


logger = logging.getLogger(__name__)

FILE_NAME = "app.json"


@dataclass
class Prefs:
    mouse: bool = True  # Eyetek Mouse runs along with the server


def prefs_path():
    return os.path.join(get_app_dir(), FILE_NAME)


def logs_dir():
    return get_app_subdir("logs")


def load(path=None):
    """The saved choices; the defaults for any missing or unreadable."""
    path = path or prefs_path()
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return Prefs()
    except (OSError, ValueError) as e:
        logger.warning("Can't read %s (%s): using the defaults", path, e)
        return Prefs()
    if not isinstance(data, dict):
        return Prefs()
    known = {
        f.name: data[f.name]
        for f in fields(Prefs)
        if isinstance(data.get(f.name), type(getattr(Prefs(), f.name)))
    }
    return Prefs(**known)


def save(prefs, path=None):
    """Written whole, then moved in place: a crash leaves the old file."""
    path = path or prefs_path()
    temp = path + ".tmp"
    try:
        with open(temp, "w") as f:
            json.dump(asdict(prefs), f, indent=2)
        os.replace(temp, path)
    except OSError as e:
        logger.warning("Can't save %s: %s", path, e)
