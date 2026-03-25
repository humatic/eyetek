import os
import platform
import uuid

from os.path import expanduser, join


APP_NAME = 'Eyetek'


def get_app_dir(app_name=None):

    app_name = app_name or APP_NAME

    system = platform.system()

    if system == 'Windows':
        # Get LOCALAPPDATA on Windows
        local_app_data = os.getenv(
            'LOCALAPPDATA', expanduser('~\\AppData\\Local'))
        app_dir = join(local_app_data, app_name)

    elif system == 'Darwin':
        # Use ~/Library/Application Support/ on macOS
        app_dir = join(expanduser('~/Library/Application Support'), app_name)

    else:
        # On Linux, use the XDG Base Directory standard
        xdg_data_home = os.getenv(
            'XDG_DATA_HOME', expanduser('~/.local/share'))
        app_dir = join(xdg_data_home, app_name.lower())

    # Create the directory if it doesn't exist
    os.makedirs(app_dir, exist_ok=True)

    return app_dir


def new_instance_uid():
    return uuid.uuid4().hex


def get_instance_uid(base_dir=None):
    base_dir = base_dir or get_app_dir()
    path = join(base_dir, '.instance-id')
    if not os.path.exists(path):
        with open(path, 'w') as f:
            f.write(new_instance_uid())
    with open(path, 'r') as f:
        return f.read().strip()


def get_platform_info():
    info = platform.uname()._asdict()
    info['node_id'] = uuid.getnode()  # hardware address
    info['instance_uid'] = get_instance_uid()
    name_args = list(filter(None, [
        info['node'],
        info['system'],
        info['machine'],
        '(%s)' % info['instance_uid'][:6],
        ]))
    info['platform_name'] = ' '.join(name_args)
    return info


def get_calib_dir(base_dir=None):
    base_dir = base_dir or get_app_dir()
    path = join(base_dir, 'calib')
    os.makedirs(path, exist_ok=True)
    return path


def get_calib_model_paths():
    calib_dir = get_calib_dir()
    paths = [p for p in os.listdir(calib_dir) if p.endswith('.pt')]
    paths = sorted(paths)
    paths = [os.path.join(calib_dir, p) for p in paths]
    return paths


def get_record_dir(base_dir=None):
    base_dir = base_dir or get_app_dir()
    path = join(base_dir, 'record')
    os.makedirs(path, exist_ok=True)
    return path
