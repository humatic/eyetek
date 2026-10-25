import os
import platform
import uuid

from os.path import expanduser, join


__all__ = [
    "get_app_dir",
    "get_app_subdir",
    "new_instance_uid",
    "get_instance_uid",
    "get_platform_info",
    "list_files_with_ext",
    "get_calib_dir",
    "get_calib_model_paths",
    "get_record_dir",
    "get_gesture_dir",
    "get_gesture_model_paths",
]


APP_NAME = "Eyetek"


# Environment variable that overrides the app directory, e.g. to keep
# separate data sets or to isolate tests
APP_DIR_ENV_VAR = "EYETEK_HOME"


def get_app_dir(app_name=None):

    app_name = app_name or APP_NAME

    system = platform.system()

    override = os.getenv(APP_DIR_ENV_VAR)
    if override and app_name == APP_NAME:
        app_dir = os.path.abspath(os.path.expanduser(override))

    elif system == "Windows":
        # Get LOCALAPPDATA on Windows
        local_app_data = os.getenv(
            "LOCALAPPDATA", expanduser("~\\AppData\\Local")
        )
        app_dir = join(local_app_data, app_name)

    elif system == "Darwin":
        # Use ~/Library/Application Support/ on macOS
        app_dir = join(expanduser("~/Library/Application Support"), app_name)

    else:
        # On Linux, use the XDG Base Directory standard
        xdg_data_home = os.getenv(
            "XDG_DATA_HOME", expanduser("~/.local/share")
        )
        app_dir = join(xdg_data_home, app_name.lower())

    # Create the directory if it doesn't exist
    os.makedirs(app_dir, exist_ok=True)

    return app_dir


def get_app_subdir(name, base_dir=None):
    base_dir = base_dir or get_app_dir()
    path = join(base_dir, name)
    os.makedirs(path, exist_ok=True)
    return path


def new_instance_uid():
    return uuid.uuid4().hex


def get_instance_uid(base_dir=None):
    base_dir = base_dir or get_app_dir()
    path = join(base_dir, ".instance-id")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(new_instance_uid())
    with open(path, "r") as f:
        return f.read().strip()


def get_platform_info():
    info = platform.uname()._asdict()
    info["node_id"] = uuid.getnode()  # hardware address
    info["instance_uid"] = get_instance_uid()
    name_args = list(
        filter(
            None,
            [
                info["node"],
                info["system"],
                info["machine"],
                "(%s)" % info["instance_uid"][:6],
            ],
        )
    )
    info["platform_name"] = " ".join(name_args)
    return info


def list_files_with_ext(folder_path, ext):
    if not os.path.isdir(folder_path):
        raise OSError("Folder path expected")
    paths = [p for p in os.listdir(folder_path) if p.endswith(ext)]
    paths = sorted(paths)
    paths = [os.path.join(folder_path, p) for p in paths]
    return paths


def get_calib_dir(base_dir=None):
    return get_app_subdir("calib", base_dir=base_dir)


def get_calib_model_paths():
    return list_files_with_ext(get_calib_dir(), ".pt")


def get_record_dir(base_dir=None):
    return get_app_subdir("record", base_dir=base_dir)


def get_gesture_dir(base_dir=None):
    return get_app_subdir("gesture", base_dir=base_dir)


def get_gesture_model_paths():
    return list_files_with_ext(get_gesture_dir(), ".pt")
