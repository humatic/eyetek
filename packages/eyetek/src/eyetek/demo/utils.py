import os

from datetime import datetime
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QRect, QSize, QSizeF, Qt

from eyetek.common.system import get_calib_dir


INCH_TO_CM = 1 / 2.54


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
    calib_dir = get_calib_dir()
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


def get_screen_dims(meta):
    # Physical screen dimensions (width, height) in centimeters per run.
    # Note that depending on what information the underlying system
    # provides the value for `physicalSize` might not be entirely accurate.
    screen = QApplication.instance().primaryScreen()
    win_w, win_h = screen.physicalSize  # millimeters
    win_w /= 10
    win_h /= 10
    return win_w, win_h


def get_screen_ppcm():

    # Factor to convert cm to pixels
    screen = QApplication.instance().primaryScreen()
    ppcm = INCH_TO_CM * screen.physicalDotsPerInch()
    return ppcm
