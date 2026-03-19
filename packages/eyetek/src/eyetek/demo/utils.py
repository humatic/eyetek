import cv2 as cv
import json
import os
import platform
import rich

from collections import namedtuple
from cv2_enumerate_cameras import enumerate_cameras
from datetime import datetime
from os.path import expanduser, join
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import (
    QRect,
    QSize,
    QSizeF,
    Qt,
    )
from PySide6.QtMultimedia import QMediaDevices

from .assets import get_asset_path

APP_NAME = 'Eyetek'

INCH_TO_CM = 1 / 2.54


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


def get_finetune_dir(base_dir=None):
    base_dir = base_dir or get_app_dir()
    path = join(base_dir, 'calib')
    os.makedirs(path, exist_ok=True)
    return path


def _calib_model_path_to_label(path):
    name, ext = os.path.splitext(os.path.basename(path))
    try:
        _, timestamp, loss = name.split('_')
        date = datetime.fromtimestamp(int(timestamp))
        loss = int(loss) / 100
    except Exception:
        pass
    else:
        date = date.strftime('%Y-%m-%d %H:%M')
        name = f'{date} (loss={loss:0.2f})'
    return name


def list_calib_models(labels=True, reverse=True):
    calib_dir = get_finetune_dir()
    paths = [p for p in os.listdir(calib_dir) if p.endswith('.pt')]
    paths = sorted(paths, reverse=reverse)
    paths = [os.path.join(calib_dir, p) for p in paths]
    if not paths:
        return paths
    if labels:
        paths = [(p, _calib_model_path_to_label(p)) for p in paths]
    return paths


def find_latest_calib_model():
    paths = list_calib_models(labels=False, reverse=True)
    if not paths:
        return None
    return paths[0]


def has_calib_model():
    return find_latest_calib_model() is not None


def get_abs_origin(main_window, app_widget):
    """
    Return the position adjustment required to keep model inferences
    independent from absolute window position.
    """
    window_geo = main_window.geometry()
    widget_geo = app_widget.geometry()
    return (
        window_geo.x() + widget_geo.x(),
        window_geo.y() + widget_geo.y(),
        )


def get_screen_params():
    screen = QApplication.instance().primaryScreen()
    properties = [
        'availableGeometry',
        'availableSize',
        'availableVirtualGeometry',
        'availableVirtualSize',
        'depth',
        'devicePixelRatio',
        'geometry',
        'logicalDotsPerInch',
        'logicalDotsPerInchX',
        'logicalDotsPerInchY',
        'manufacturer',
        'model',
        'name',
        'nativeOrientation',
        'orientation',
        'physicalDotsPerInch',
        'physicalDotsPerInchX',
        'physicalDotsPerInchY',
        'physicalSize',
        'primaryOrientation',
        'refreshRate',
        'serialNumber',
        'size',
        'virtualGeometry',
        'virtualSize',
        ]

    params = {}
    for prop in properties:
        val = getattr(screen, prop)()
        if isinstance(val, QRect):
            val = (val.x(), val.y(), val.width(), val.height())
        elif isinstance(val, (QSize, QSizeF)):
            val = val.toTuple()
        elif isinstance(val, Qt.ScreenOrientation):
            val = str(val)
        params[prop] = val

    return params


def get_camera_specs():
    path = get_asset_path('cameras.json')
    with open(path, 'r') as f:
        data = json.load(f)
    return data


def get_screen_ppcm():

    # Factor to convert cm to pixels
    screen = QApplication.instance().primaryScreen()
    ppcm = INCH_TO_CM * screen.physicalDotsPerInch()
    return ppcm


def qt_list_camera_names():
    # TODO: clean this up. app should be passable.
    app = QApplication([])  # QApplication is required for multimedia classes
    cameras = QMediaDevices.videoInputs()
    camera_names = [camera.description() for camera in cameras]
    app.quit()  # Clean up the application
    return camera_names

    # Get the list of camera names
    # camera_names = list_camera_names()
    # print("Available Cameras:")
    # for name in camera_names:
    #     print(f" - {name}")


CameraInfo = namedtuple(
    'CameraInfo', ['index', 'name', 'backend_id', 'backend_name'])


def list_opencv_cameras():

    # Enumerate cameras using `cv2_enumerate_cameras` package.
    # Note that this doesn't support MacOS yet. Also, the indices are
    # the backed ID plus the index.
    camera_names = {
        camera_info.index: camera_info.name
        for camera_info in enumerate_cameras()}

    # Temporarily set opencv log level to silent
    log_level = cv.utils.logging.getLogLevel()
    cv.utils.logging.setLogLevel(0)

    # Try opening cameras indices up to some limit. Note that cameras
    # can sometimes skip index values. Create a list of cameras including
    # all useful info.
    cameras = []

    try:
        for index in range(10):
            cap = cv.VideoCapture(index)
            if not cap.isOpened():
                continue
            else:
                backend_id = int(cap.get(cv.CAP_PROP_BACKEND))
                cameras.append(CameraInfo(
                    index,
                    camera_names.get(index + backend_id),
                    backend_id,
                    cap.getBackendName()),
                    )
            cap.release()
    finally:
        cv.utils.logging.setLogLevel(log_level)

    return cameras


class CameraList:

    _results = None

    @classmethod
    def _call(cls, refresh=False):
        if cls._results is None or refresh:
            cls._results = list_opencv_cameras()
        return list(cls._results)

    def __call__(self, *args, **kwargs):
        return self._call(*args, **kwargs)


get_camera_list = CameraList()


class EWA:

    def __init__(self, alpha):
        self.alpha = alpha
        self.value = None

    def report(self, value):
        if self.value is None:
            self.value = value
        else:
            self.value = self.alpha * value + (1 - self.alpha) * self.value
        return self.value


if __name__ == '__main__':
    cameras = get_camera_list(refresh=True)
    rich.print(cameras)
