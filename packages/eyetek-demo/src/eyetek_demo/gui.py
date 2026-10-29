import argparse
import logging
import multiprocessing as mp
import queue
import rich
import signal
import sys
import threading

from PySide6.QtCore import Qt, QTimer, QSize, QEvent, Signal
from PySide6.QtGui import (
    QIcon,
    QStandardItemModel,
    QStandardItem,
    QPainter,
    QPalette,
    QColor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListView,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from eyetek.common import MainProgram, BadInput
from eyetek.camera import list_opencv_cameras
from eyetek.server import ServerMixin, add_public_argument, warn_if_public
from eyetek.plugin import validate_plugins

from eyetek import __version__
from .apps import (
    CursorApp,
    GridApp,
    KeyboardApp,
    RecordingApp,
    CycleRecordingApp,
    GestureRecordingApp,
    DwellCalibrationApp,
    GestureCalibrationApp,
)
from .assets import get_asset_path

# from .model import Finetuner
from .signal_bridge import SignalBridgeLoop, SignalBridgeMixin
from .utils import (
    has_calib_model,
    list_calib_models,
)


logger = logging.getLogger(__name__)


class HomeToolButton(QToolButton):
    def __init__(self, *args, dark=False, **kwargs):
        super().__init__(*args, **kwargs)
        icon_path = "house-1-white.png" if dark else "house-1-black.png"
        icon = QIcon(get_asset_path(icon_path))
        self.setIcon(icon)
        self.setFixedSize(40, 40)
        if dark:
            self.setStyleSheet("background-color: #19191A;")


class PrimaryButton(QPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setStyleSheet("""
            QPushButton {
                background-color: qlineargradient(
                    x1: 0, y1: 0, x2: 0, y2: 1,
                    stop: 0 #454554, stop: 1 #0C0C13);
                border: none;
                padding-top: 8;
                padding-bottom: 8;
                color: #FFFFFF;
            }
            QPushButton:hover {
                background-color: #FFFFFF;
                border: 2px solid #111116;
                color: #000000;
            }
            QPushButton:pressed {
            }
            QPushButton * {
                background: transparent;
            }
            QPushButton QLabel {
                color: #FFFFFF;
            }
            QPushButton QLabel:disabled {
                color: #AAAAAA;
            }
        """)


class ProgramSelectButton(PrimaryButton):
    def __init__(self, icon_name, text, parent=None):
        super().__init__(parent)

        self.setFixedSize(128, 128)

        icon_size = QSize(48, 48)
        self.icon_light = QIcon(
            get_asset_path(icon_name + "-white.png")
        ).pixmap(icon_size)
        self.icon_dark = QIcon(
            get_asset_path(icon_name + "-black.png")
        ).pixmap(icon_size)

        # Create a vertical layout for the button
        layout = QVBoxLayout(self)
        self.setLayout(layout)

        # Create a label for the icon
        self.icon_label = QLabel()
        self.icon_label.setPixmap(self.icon_light)
        layout.addWidget(self.icon_label, alignment=Qt.AlignCenter)

        # Create a label for the text
        self.text_label = QLabel(text)
        layout.addWidget(self.text_label, alignment=Qt.AlignCenter)

        # Center the layout inside the button
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignCenter)

        self.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.HoverEnter:
            if self.isEnabled():
                self.icon_label.setPixmap(self.icon_dark)
                self.text_label.setStyleSheet("color: #000000;")
        elif event.type() == QEvent.HoverLeave:
            self.icon_label.setPixmap(self.icon_light)
            self.text_label.setStyleSheet("")

        return super().eventFilter(obj, event)


class BaseScreen(QWidget):
    def __init__(self, main_window):
        super().__init__(parent=main_window)
        self.main_window = main_window

    @property
    def is_advanced_view(self):
        return self.main_window.advanced

    @property
    def should_auto_save_records(self):
        return self.main_window.auto_save_records

    def change_screen_func(self, screen_name):
        def func():
            self.main_window.change_screen(screen_name)

        return func

    def home_screen_func(self):
        return self.change_screen_func("home")

    def get_footer_layout(self):

        home_button = HomeToolButton()
        home_button.clicked.connect(self.home_screen_func())

        layout = QHBoxLayout()
        layout.addWidget(home_button)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setAlignment(Qt.AlignLeft | Qt.AlignBottom)

        return layout


class LargeButtonNavMixin(BaseScreen):
    def get_buttons_widget_args(self):
        raise NotImplementedError

    def get_buttons_widget(self, button_args=None):

        if button_args is None:
            button_args = self.get_buttons_widget_args()

        assert isinstance(button_args, list)

        # Create a horizontal layout for the buttons
        buttons_layout = QHBoxLayout()
        buttons_layout.setContentsMargins(20, 20, 20, 20)
        buttons_layout.setSpacing(12)
        buttons = {}
        for args, screen in button_args:
            b = ProgramSelectButton(*args)
            b.clicked.connect(self.change_screen_func(screen))
            buttons_layout.addWidget(b)
            buttons[screen] = b
        buttons_widget = QWidget()
        buttons_widget.setLayout(buttons_layout)

        return buttons_widget, buttons


class HomeScreen(LargeButtonNavMixin, BaseScreen):
    def __init__(self, main_window):
        super().__init__(main_window)

        buttons_widget, self.buttons = self.get_buttons_widget()

        self.alert_text = "Calibrate to enable all functions"
        self.alert_label = QLabel(self.alert_text)
        self.alert_label.setStyleSheet("font-size: 18px; font-weight: medium;")

        self.auto_disable_buttons()

        # Create a main layout to center the white box
        main_layout = QVBoxLayout()
        main_layout.addWidget(
            self.alert_label,
            stretch=1,
            alignment=Qt.AlignBottom | Qt.AlignCenter,
        )
        main_layout.addWidget(buttons_widget, alignment=Qt.AlignCenter)
        main_layout.addStretch(stretch=1)
        self.setLayout(main_layout)

    def get_buttons_widget_args(self):
        button_args = [
            (("cursor-move-direction", "Calibrate"), "calib_config"),
            (("alphabet", "Keyboard"), "keyboard_config"),
            (("cursor-double-click-3", "Test Cursor"), "cursor_config"),
            (("grid-artboard", "Test Grid"), "grid_config"),
            (("meeting-camera", "Record Data"), "record_config"),
        ]

        # Exclude buttons if simplified view
        # if not self.is_advanced_view:
        #     exclude = ['keyboard_config', 'grid_config']
        #     button_args = list(
        #         filter(lambda tup: tup[1] not in exclude, button_args))

        return button_args

    def auto_disable_buttons(self):
        enable = has_calib_model()
        for screen in ["keyboard_config", "grid_config", "cursor_config"]:
            b = self.buttons.get(screen)
            if b:
                b.setEnabled(enable)
        text = "" if enable else self.alert_text
        self.alert_label.setText(text)


class BaseSecondaryButtonScreen(LargeButtonNavMixin, BaseScreen):
    def __init__(self, main_window):
        super().__init__(main_window)

        # Big buttons
        buttons_widget, self.buttons = self.get_buttons_widget()

        # Footer
        footer_layout = self.get_footer_layout()

        # Create a main layout to center the white box
        main_layout = QVBoxLayout()
        main_layout.setSpacing(0)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addStretch(stretch=1)
        main_layout.addWidget(buttons_widget, alignment=Qt.AlignCenter)
        main_layout.addLayout(footer_layout, stretch=1)
        # main_layout.addStretch(stretch=1)
        self.setLayout(main_layout)


class SelectRecordTypeScreen(BaseSecondaryButtonScreen):
    def get_buttons_widget_args(self):

        button_args = [
            (("meeting-camera", "Random"), "random_record_config"),
            (("meeting-camera", "Cycle"), "cycle_record_config"),
            (("meeting-camera", "Gesture"), "gesture_record_config"),
        ]

        # Exclude buttons if simplified view
        # if not self.is_advanced_view:
        #     exclude = ['cycle_record_config']
        #     button_args = list(
        #         filter(lambda tup: tup[1] not in exclude, button_args))

        return button_args


class SelectCalibrationTypeScreen(BaseSecondaryButtonScreen):
    def get_buttons_widget_args(self):

        button_args = [
            (("cursor-move-direction", "Eyes / Head"), "dwell_calib_config"),
            (("cursor-move-direction", "Gestures"), "gesture_calib_config"),
        ]

        return button_args


class ConfigDialog(QWidget):
    def __init__(self, title, start_app, settings_layout):
        super().__init__()
        self.setMinimumWidth(400)

        # Set white background
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("ConfigDialog { background-color: white; }")

        # Title text
        header = QLabel(title)
        header.setStyleSheet(
            "font-size: 18px; font-weight: medium; padding: 0;"
        )

        # Primary button
        primary_button = PrimaryButton("Start")
        primary_button.clicked.connect(start_app)

        # Layout
        layout = QVBoxLayout()
        layout.setSpacing(24)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(header)
        if settings_layout:
            settings_layout.setSpacing(12)
            settings_layout.setContentsMargins(0, 0, 0, 0)
            layout.addLayout(settings_layout)
        layout.addWidget(primary_button)
        self.setLayout(layout)


class CameraListMixin:
    def __init__(
        self,
        *args,
        camera_required=True,
        multi_camera=False,
        **kwargs,
    ):
        self._camera_required = camera_required
        self._multi_camera = multi_camera
        self.camera_combo = QComboBox()
        self.refresh_camera_list()
        super().__init__(*args, **kwargs)

    def refresh_camera_list(self):

        cameras = list_opencv_cameras()
        labels = [
            "%s [%s]" % (x.name or x.index, x.backend_name) for x in cameras
        ]

        if self._multi_camera:
            cameras.insert(0, list(cameras))
            labels.insert(0, "All")
        if not self._camera_required:
            cameras.append([])
            labels.append("None")

        self._camera_list = cameras
        self.camera_combo.clear()
        self.camera_combo.addItems(labels)

    def get_camera_info(self):
        idx = self.camera_combo.currentIndex()
        info = self._camera_list[idx]
        rich.print(info)
        return info


class BaseConfigScreen(CameraListMixin, BaseScreen):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Dialog box
        dialog_layout = QHBoxLayout()
        dialog_layout.addStretch(stretch=1)
        dialog_layout.addWidget(self.get_dialog_widget())
        dialog_layout.addStretch(stretch=1)

        # Footer
        footer_layout = self.get_footer_layout()

        # Main layout
        main_layout = QVBoxLayout()
        main_layout.setSpacing(0)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addStretch(stretch=1)
        main_layout.addLayout(dialog_layout, stretch=1)
        main_layout.addLayout(footer_layout, stretch=1)

        self.setLayout(main_layout)

    def start_app(self):
        app = self.get_app_instance()
        self.main_window.start_app(app)

    def get_dialog_widget(self):
        header_text = self.get_header_text()
        settings_layout = self.get_settings_layout()
        return ConfigDialog(header_text, self.start_app, settings_layout)

    def get_settings_layout(self):
        return None

    def get_app_instance(self):
        raise NotImplementedError

    def get_header_text(self):
        raise NotImplementedError

    def _text2bool(self, text):
        return text.lower() == "yes"


class ModelListMixin:
    def __init__(self, *args, **kwargs):
        self.model_combo = QComboBox()
        self.refresh_model_list()
        super().__init__(*args, **kwargs)

    def refresh_model_list(self):
        self._model_list = list_calib_models()
        labels = [x[1] for x in self._model_list]
        self.model_combo.clear()
        self.model_combo.addItems(labels)

    def get_model_path(self):
        idx = self.model_combo.currentIndex()
        path = self._model_list[idx][0]
        return path


class MultiGestureWidget(QListView):
    def __init__(self, available, selected, max_selected=5):
        super().__init__()

        self.max_selected = max_selected

        selected = selected[:max_selected]
        assert all((x in available) for x in selected)

        # self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

        model = QStandardItemModel()

        # Populate the model with checkable items
        for i, gest in enumerate(available):
            item = QStandardItem(gest)
            item.setCheckable(True)
            item.setCheckState(
                Qt.Checked if gest in selected else Qt.Unchecked
            )

            # Disable checkbox auto-toggling by making items non-editable
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)

            model.appendRow(item)

        self.setModel(model)

        self.clicked.connect(self.toggle_item_check)

        # model.itemChanged.connect(self.on_item_changed)

        rows_to_show = 6.6
        total_height = self.sizeHintForRow(0) * rows_to_show
        self.setMinimumHeight(total_height)

    def toggle_item_check(self, index):
        """
        Toggle the check state when the item is clicked anywhere.
        """
        item = self.model().itemFromIndex(index)
        if item:
            item.setCheckState(
                Qt.Checked
                if item.checkState() == Qt.Unchecked
                else Qt.Unchecked
            )

            state = (
                "Checked" if item.checkState() == Qt.Checked else "Unchecked"
            )
            print(f"{item.text()} is {state}")

    def list_selected(self):
        checked_items = []
        model = self.model()
        for row in range(model.rowCount()):
            item = model.item(row)
            if item.checkState() == Qt.Checked:
                checked_items.append(item.text())
        return checked_items


def _get_fullscreen_combobox():
    widget = QComboBox()
    widget.addItems(["Yes", "No"])
    return widget


class KeyboardConfigScreen(ModelListMixin, BaseConfigScreen):
    def get_header_text(self):
        return "Configure Keyboard"

    def get_app_instance(self):
        kwargs = self.get_settings()
        return KeyboardApp(self.main_window, **kwargs)

    def get_settings_layout(self):

        self.selected_gestures = MultiGestureWidget(
            KeyboardApp.GESTURES, KeyboardApp.DEFAULT_GESTURES
        )

        self.fullscreen = _get_fullscreen_combobox()

        self.save_video = QComboBox()
        self.save_video.addItems(["Yes", "No"])
        self.save_video.setCurrentText("No")

        layout = QFormLayout()

        label = QLabel("Gestures:\n(Select 5)")
        label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        layout.addRow(label, self.selected_gestures)

        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Save video:", self.save_video)
        layout.addRow("Calibration:", self.model_combo)
        layout.addRow("Camera:", self.camera_combo)

        return layout

    def get_settings(self):
        gestures = [
            KeyboardApp.GESTURE_LABEL_MAP[label]
            for label in self.selected_gestures.list_selected()
        ]
        return dict(
            gestures=gestures,
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            model_path=self.get_model_path(),
            cameras=self.get_camera_info(),
            save_video=self._text2bool(self.save_video.currentText()),
        )


class GridConfigScreen(ModelListMixin, BaseConfigScreen):
    def get_header_text(self):
        return "Configure Grid Test"

    def get_app_instance(self):
        kwargs = self.get_settings()
        locs = kwargs.pop("locs")
        return GridApp(self.main_window, rows=locs[1], cols=locs[0], **kwargs)

    def get_settings_layout(self):

        track_mode = QComboBox()
        track_mode.addItems(GridApp.TRACK_MODES)
        track_mode.setCurrentText(GridApp.DEFAULT_TRACK_MODE)
        self.track_mode = track_mode

        select_mode = QComboBox()
        select_mode.addItems(GridApp.SELECT_MODES)
        select_mode.setCurrentText(GridApp.DEFAULT_SELECT_MODE)
        self.select_mode = select_mode

        locations = QComboBox()
        locations.addItems(
            [f"{x * y} ({x}x{y})" for x, y in GridApp.LOCATION_OPTIONS]
        )
        self.locations = locations

        fit_mode = QComboBox()
        fit_mode.addItems(GridApp.FIT_MODES)
        self.fit_mode = fit_mode

        self.fullscreen = _get_fullscreen_combobox()

        layout = QFormLayout()
        layout.addRow("Tracking mode:", track_mode)
        layout.addRow("Selection mode:", select_mode)
        layout.addRow("Locations:", locations)
        layout.addRow("Location fit:", fit_mode)
        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Calibration:", self.model_combo)
        layout.addRow("Camera:", self.camera_combo)

        return layout

    def get_settings(self):
        loc_id = self.locations.currentIndex()
        return dict(
            track_mode=self.track_mode.currentText(),
            select_mode=self.select_mode.currentText(),
            locs=GridApp.LOCATION_OPTIONS[loc_id],
            fit_mode=self.fit_mode.currentText(),
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            model_path=self.get_model_path(),
            cameras=self.get_camera_info(),
        )


class CursorConfigScreen(ModelListMixin, BaseConfigScreen):
    def get_header_text(self):
        return "Configure Cursor Test"

    def get_app_instance(self):
        kwargs = self.get_settings()
        return CursorApp(self.main_window, **kwargs)

    def get_settings_layout(self):

        track_mode = QComboBox()
        track_mode.addItems(CursorApp.TRACK_MODES)
        track_mode.setCurrentText(CursorApp.DEFAULT_TRACK_MODE)
        self.track_mode = track_mode

        curs_size = QSpinBox()
        curs_size.setRange(1, 1000)
        curs_size.setValue(CursorApp.DEFAULT_CURSOR_SIZE)
        self.curs_size = curs_size

        dwell_time = QDoubleSpinBox()
        dwell_time.setRange(0.01, 99)
        dwell_time.setSingleStep(0.01)
        dwell_time.setDecimals(2)
        dwell_time.setValue(CursorApp.DEFAULT_DWELL_TIME)
        self.dwell_time = dwell_time

        self.fullscreen = _get_fullscreen_combobox()

        layout = QFormLayout()
        layout.addRow("Tracking mode:", track_mode)
        layout.addRow("Cursor size:", curs_size)
        layout.addRow("Dwell time:", dwell_time)
        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Calibration:", self.model_combo)
        layout.addRow("Camera:", self.camera_combo)

        return layout

    def get_settings(self):
        return dict(
            track_mode=self.track_mode.currentText(),
            cursor_size=self.curs_size.value(),
            dwell_time=self.dwell_time.value(),
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            model_path=self.get_model_path(),
            cameras=self.get_camera_info(),
        )


class BaseRecordConfigScreen(BaseConfigScreen):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("camera_required", False)
        kwargs.setdefault("multi_camera", True)
        super().__init__(*args, **kwargs)

    def get_header_text(self):
        return "Configure Recording"


class RecordConfigScreen(BaseRecordConfigScreen):
    def get_settings(self):
        loc_id = self.locations.currentIndex()
        return dict(
            locs=RecordingApp.LOCATION_OPTIONS[loc_id],
            repeat=self.repeat.value(),
            dwell=self.dwell.value(),
            transit=self.transit.value(),
            randomize=self._text2bool(self.randomize.currentText()),
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            cameras=self.get_camera_info(),
        )

    def get_app_instance(self):
        settings = self.get_settings()
        locs = settings.pop("locs")
        return RecordingApp(
            self.main_window,
            rows=locs[1],
            cols=locs[0],
            auto_save_records=self.should_auto_save_records,
            **settings,
        )

    def get_settings_layout(self, **defaults):

        locations = QComboBox()
        locations.addItems(
            [f"{x * y} ({x}x{y})" for x, y in RecordingApp.LOCATION_OPTIONS]
        )
        self.locations = locations

        repeat = QSpinBox()
        repeat.setRange(1, 99)
        repeat.setValue(2)
        self.repeat = repeat

        dwell = QDoubleSpinBox()
        dwell.setRange(0.1, 60)
        dwell.setSingleStep(0.1)
        dwell.setDecimals(1)
        dwell.setValue(RecordingApp.DEFAULT_DWELL)
        self.dwell = dwell

        transit = QDoubleSpinBox()
        transit.setRange(0.1, 60)
        transit.setSingleStep(0.1)
        transit.setDecimals(1)
        transit.setValue(RecordingApp.DEFAULT_TRANSIT)
        self.transit = transit

        randomize_options = ["Yes", "No"]
        randomize = QComboBox()
        randomize.addItems(randomize_options)
        if "randomize" in defaults:
            i = randomize_options.index(defaults["randomize"])
            randomize.setCurrentIndex(i)
        self.randomize = randomize

        self.fullscreen = _get_fullscreen_combobox()

        layout = QFormLayout()
        # layout.setFormAlignment(Qt.AlignCenter)
        layout.addRow("Locations:", locations)
        layout.addRow("Repeat:", repeat)
        layout.addRow("Dwell time (s):", dwell)
        layout.addRow("Transit time (s):", transit)
        layout.addRow("Randomize:", randomize)
        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Camera:", self.camera_combo)

        return layout


class CycleRecordConfigScreen(BaseRecordConfigScreen):
    def get_settings(self):
        return dict(
            repeat=self.repeat.value(),
            lambda_x=self.lambda_x.value(),
            lambda_y=self.lambda_y.value(),
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            cameras=self.get_camera_info(),
        )

    def get_app_instance(self):
        settings = self.get_settings()
        return CycleRecordingApp(
            self.main_window,
            auto_save_records=self.should_auto_save_records,
            **settings,
        )

    def get_settings_layout(self, **defaults):

        repeat = QSpinBox()
        repeat.setRange(1, 99)
        repeat.setValue(2)
        self.repeat = repeat

        lambda_x = QSpinBox()
        lambda_x.setRange(1, 99)
        lambda_x.setValue(CycleRecordingApp.DEFAULT_LAMBDA_X)
        self.lambda_x = lambda_x

        lambda_y = QSpinBox()
        lambda_y.setRange(1, 99)
        lambda_y.setValue(CycleRecordingApp.DEFAULT_LAMBDA_Y)
        self.lambda_y = lambda_y

        self.fullscreen = _get_fullscreen_combobox()

        layout = QFormLayout()
        # layout.setFormAlignment(Qt.AlignCenter)
        layout.addRow("Repeat:", repeat)
        layout.addRow("λx:", lambda_x)
        layout.addRow("λy:", lambda_y)
        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Camera:", self.camera_combo)

        return layout


class GestureRecordConfigScreen(BaseRecordConfigScreen):
    def get_settings(self):
        return dict(
            repeat=self.repeat.value(),
            gesture_mode=self.gest_mode.currentText(),
            pause_dur=self.pause_dur.value(),
            gest_dur=self.gest_dur.value(),
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            cameras=self.get_camera_info(),
        )

    def get_app_instance(self):
        settings = self.get_settings()
        return GestureRecordingApp(
            self.main_window,
            auto_save_records=self.should_auto_save_records,
            **settings,
        )

    def get_settings_layout(self, **defaults):

        repeat = QSpinBox()
        repeat.setRange(1, 99)
        repeat.setValue(2)
        self.repeat = repeat

        gest_mode = QComboBox()
        gest_mode.addItems(
            [mode for mode in GestureRecordingApp.GESTURE_MODES]
        )
        gest_mode.setCurrentText(GestureRecordingApp.DEFAULT_GESTURE_MODE)
        self.gest_mode = gest_mode

        gest_dur = QDoubleSpinBox()
        gest_dur.setRange(0.1, 60)
        gest_dur.setSingleStep(0.1)
        gest_dur.setDecimals(1)
        gest_dur.setValue(GestureRecordingApp.DEFAULT_GEST_DUR)
        self.gest_dur = gest_dur

        pause_dur = QDoubleSpinBox()
        pause_dur.setRange(0.1, 60)
        pause_dur.setSingleStep(0.1)
        pause_dur.setDecimals(1)
        pause_dur.setValue(GestureRecordingApp.DEFAULT_PAUSE_DUR)
        self.pause_dur = pause_dur

        self.fullscreen = _get_fullscreen_combobox()

        layout = QFormLayout()
        # layout.setFormAlignment(Qt.AlignCenter)
        layout.addRow("Repeat:", repeat)
        layout.addRow("Mode:", gest_mode)
        layout.addRow("Transit time (s):", gest_dur)
        layout.addRow("Pause time (s):", pause_dur)
        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Camera:", self.camera_combo)

        return layout


class DwellCalibrateConfigScreen(BaseConfigScreen):
    def get_header_text(self):
        return "Configure Calibration"

    def get_settings(self):
        if self.is_advanced_view:
            dwell_kwargs = dict(
                dwell_time=self.dwell_time.value(),
                act_thresh=self.act_thresh.value(),
                window_dur=self.window_dur.value(),
                vel_scale_0=self.vel_scale_0.value(),
                vel_scale_1=self.vel_scale_1.value(),
                ewma_alpha=self.ewma_alpha.value(),
            )
            reset_time = self.reset_time.value()
        else:
            preset_id = self.dwell_preset.currentIndex()
            preset = DwellCalibrationApp.DWELL_PRESETS[preset_id]
            dwell_kwargs = dict(preset["dwell_kwargs"])
            reset_time = DwellCalibrationApp.DEFAULT_RESET_TIME
        return dict(
            **dwell_kwargs,
            reset_time=reset_time,
            repeat=self.repeat.value(),
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            cameras=self.get_camera_info(),
        )

    def get_app_instance(self):
        settings = self.get_settings()
        return DwellCalibrationApp(self.main_window, **settings)

    def get_settings_layout(self, **defaults):

        repeat = QSpinBox()
        repeat.setRange(1, 99)
        repeat.setValue(DwellCalibrationApp.DEFAULT_REPEAT)
        self.repeat = repeat

        self.fullscreen = _get_fullscreen_combobox()

        if not self.is_advanced_view:
            dwell_preset = QComboBox()
            dwell_preset.addItems(
                [x["label"] for x in DwellCalibrationApp.DWELL_PRESETS]
            )
            dwell_preset.setCurrentIndex(
                DwellCalibrationApp.DWELL_PRESETS_DEFAULT_INDEX
            )
            self.dwell_preset = dwell_preset

            layout = QFormLayout()
            layout.addRow("Repeat:", repeat)
            layout.addRow("Dwell sensitivity:", dwell_preset)
            layout.addRow("Full screen:", self.fullscreen)
            layout.addRow("Camera:", self.camera_combo)

            return layout

        dwell_time = QDoubleSpinBox()
        dwell_time.setRange(0.01, 99)
        dwell_time.setSingleStep(0.01)
        dwell_time.setDecimals(2)
        dwell_time.setValue(DwellCalibrationApp.DEFAULT_DWELL_TIME)
        self.dwell_time = dwell_time

        reset_time = QDoubleSpinBox()
        reset_time.setRange(0.01, 99)
        reset_time.setSingleStep(0.01)
        reset_time.setDecimals(2)
        reset_time.setValue(DwellCalibrationApp.DEFAULT_RESET_TIME)
        self.reset_time = reset_time

        vel_scale_0 = QDoubleSpinBox()
        vel_scale_0.setRange(0.01, 99)
        vel_scale_0.setSingleStep(0.01)
        vel_scale_0.setDecimals(2)
        vel_scale_0.setValue(DwellCalibrationApp.DEFAULT_VEL_SCALE_0)
        self.vel_scale_0 = vel_scale_0

        vel_scale_1 = QDoubleSpinBox()
        vel_scale_1.setRange(0.01, 99)
        vel_scale_1.setSingleStep(0.01)
        vel_scale_1.setDecimals(2)
        vel_scale_1.setValue(DwellCalibrationApp.DEFAULT_VEL_SCALE_1)
        self.vel_scale_1 = vel_scale_1

        act_thresh = QDoubleSpinBox()
        act_thresh.setRange(0.01, 0.99)
        act_thresh.setSingleStep(0.01)
        act_thresh.setDecimals(2)
        act_thresh.setValue(DwellCalibrationApp.DEFAULT_ACT_THRESH)
        self.act_thresh = act_thresh

        window_dur = QDoubleSpinBox()
        window_dur.setRange(0.01, 99)
        window_dur.setSingleStep(0.01)
        window_dur.setDecimals(2)
        window_dur.setValue(DwellCalibrationApp.DEFAULT_WINDOW_DUR)
        self.window_dur = window_dur

        ewma_alpha = QDoubleSpinBox()
        ewma_alpha.setRange(0.01, 0.99)
        ewma_alpha.setSingleStep(0.01)
        ewma_alpha.setDecimals(2)
        ewma_alpha.setValue(DwellCalibrationApp.DEFAULT_EWMA_ALPHA)
        self.ewma_alpha = ewma_alpha

        layout = QFormLayout()
        # layout.setFormAlignment(Qt.AlignCenter)
        layout.addRow("Repeat:", repeat)
        layout.addRow("Dwell time:", dwell_time)
        layout.addRow("Reset time:", reset_time)
        layout.addRow("Vel scale 0:", vel_scale_0)
        layout.addRow("Vel scale 1:", vel_scale_1)
        layout.addRow("Threshold:", act_thresh)
        layout.addRow("Window:", window_dur)
        layout.addRow("EWMA α:", ewma_alpha)
        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Camera:", self.camera_combo)

        return layout


class GestureCalibrateConfigScreen(BaseRecordConfigScreen):
    def get_settings(self):
        return dict(
            repeat=self.repeat.value(),
            gesture_type=self.gest_select.currentText(),
            pause_dur=self.pause_dur.value(),
            gest_dur=self.gest_dur.value(),
            fullscreen=self._text2bool(self.fullscreen.currentText()),
            cameras=self.get_camera_info(),
        )

    def get_app_instance(self):
        settings = self.get_settings()
        return GestureCalibrationApp(self.main_window, **settings)

    def get_settings_layout(self, **defaults):

        repeat = QSpinBox()
        repeat.setRange(1, 99)
        repeat.setValue(8)
        self.repeat = repeat

        gest_select = QComboBox()
        gest_select.addItems(GestureCalibrationApp.GESTURES)
        gest_select.setCurrentText(GestureCalibrationApp.DEFAULT_GESTURE)
        self.gest_select = gest_select

        gest_dur = QDoubleSpinBox()
        gest_dur.setRange(0.1, 60)
        gest_dur.setSingleStep(0.1)
        gest_dur.setDecimals(1)
        gest_dur.setValue(GestureCalibrationApp.DEFAULT_GEST_DUR)
        self.gest_dur = gest_dur

        pause_dur = QDoubleSpinBox()
        pause_dur.setRange(0.1, 60)
        pause_dur.setSingleStep(0.1)
        pause_dur.setDecimals(1)
        pause_dur.setValue(GestureCalibrationApp.DEFAULT_PAUSE_DUR)
        self.pause_dur = pause_dur

        self.fullscreen = _get_fullscreen_combobox()

        layout = QFormLayout()
        # layout.setFormAlignment(Qt.AlignCenter)
        layout.addRow("Repeat:", repeat)
        layout.addRow("Gesture:", gest_select)
        layout.addRow("Transit time (s):", gest_dur)
        layout.addRow("Pause time (s):", pause_dur)
        layout.addRow("Full screen:", self.fullscreen)
        layout.addRow("Camera:", self.camera_combo)

        return layout


class CalibrateProgressScreen(BaseScreen):
    progbar_signal = Signal(int)

    def __init__(self, main_window):
        super().__init__(main_window)

        self.progbar_signal.connect(self.update_progbar)

        self._prog_queue = None  # for mp.Queue during progress updates

        self.label = QLabel("")
        progbar = QProgressBar()
        progbar.setRange(0, 100)
        progbar.valueChanged.connect(self.on_progress)
        self.progbar = progbar
        self.reset_progress()

        center_layout = QVBoxLayout()
        center_layout.setSpacing(8)
        center_layout.addWidget(
            self.label, alignment=Qt.AlignBottom | Qt.AlignHCenter
        )
        center_layout.addWidget(
            self.progbar, alignment=Qt.AlignTop | Qt.AlignHCenter
        )

        # self.spinner = QCustomSpinner(
        #     lineWidth=4, lineColor='#ea00ff', animationType='Bounce')
        # self.spinner.setMinimumSize(40, 40)
        # self.spinner.setMaximumSize(40, 40)
        # center_layout.addWidget(
        #     self.spinner, alignment=Qt.AlignCenter | Qt.AlignHCenter)

        # Footer
        footer_layout = self.get_footer_layout()

        # Main layout
        main_layout = QVBoxLayout()
        main_layout.setSpacing(0)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addStretch(stretch=1)
        main_layout.addLayout(center_layout, stretch=1)
        main_layout.addLayout(footer_layout, stretch=1)

        self.setLayout(main_layout)

    def on_progress(self, value):
        if value >= self.progbar.maximum():
            self.label.setText("Calibration Complete")

    def reset_progress(self):
        self.progbar.setValue(0)
        self.label.setText("Calibrating...")

    def update_progbar(self, value):
        self.progbar.setValue(value)
        # if value >= 100:
        #     self.main_window.goto_home_screen()

    def start_queue_listener(self):

        # Stop any previous listener and discard old queue
        self.stop_queue_listener()

        # Create a multiproc queue to capture progress updates
        self._prog_queue = mp.Queue()

        def listen():

            while self._prog_queue:
                # Get progress update from worker proc
                try:
                    item = self._prog_queue.get(timeout=0.05)
                except queue.Empty:
                    continue

                # Sentinel triggers thread exit
                if not item:
                    break

                # Update visual
                step, total = item
                value = round(100 * step / total)
                self.progbar_signal.emit(value)

        self._th = threading.Thread(target=listen, daemon=True)
        self._th.start()

        return self._prog_queue

    def stop_queue_listener(self):
        if self._prog_queue:
            self._prog_queue.put_nowait(None)
            self._prog_queue = None
            self._th.join()
            self._th = None


class AppScreen(BaseScreen):
    def __init__(self, main_window):
        super().__init__(main_window)

        self.setAttribute(
            Qt.WA_OpaquePaintEvent
        )  # we completely cover the widget
        self.setAttribute(Qt.WA_NoSystemBackground)  # avoid double bg fills
        self.setAutoFillBackground(False)

        footer_layout = self.get_footer_layout()
        self.setLayout(footer_layout)

        # Timer for animation updates
        self._timer = QTimer(self)
        self._timer.setInterval(20)  # ~50hz
        self._timer.timeout.connect(self.update)

        # Custom app
        self._app = None

    def get_app(self):
        return self._app

    def start_app(self, app):
        if self._app:
            raise RuntimeError("App already set")
        logger.info("Starting app: %s", type(app).__name__)
        self._app = app
        self._app.start()
        self._timer.start()

    def stop_app(self):
        self._timer.stop()
        if self._app:
            logger.info("Stopping app: %s", type(self._app).__name__)
            self._app.stop()
            self._app = None

    def clear_screen(self):
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), Qt.white)

    def paintEvent(self, event):
        if self._app:
            self._app.handle_paint_event(self)
        else:
            self.clear_screen()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.main_window.goto_home_screen()


class MainWindow(SignalBridgeMixin, QMainWindow):
    def __init__(
        self,
        zmq_mgr,
        server_mgr,
        advanced=True,
        auto_save_records=False,
        init_screen=None,
    ):
        super().__init__(zmq_mgr, server_mgr)

        if init_screen:
            advanced = True
        self.advanced = advanced
        self.auto_save_records = auto_save_records

        self.setWindowTitle(f"Eyetek {__version__} (EXPERIMENTAL)")
        min_w, min_h = 800, 600
        # self.setGeometry(0, 0, min_w, min_h)
        self.setMinimumSize(min_w, min_h)
        self.resize(min_w, min_h)

        self.setStyleSheet("""
            QMainWindow {
                background: qlineargradient(
                    spread:pad, x1:0, y1:0, x2:0, y2:1,
                    stop:0 #F7F7F8,
                    stop:1 #E4E4E7
                );
            }
            """)

        self.stacked_widget = QStackedWidget()
        screen_nav = []

        self.stacked_widget.addWidget(HomeScreen(self))
        screen_nav.append("home")

        self.stacked_widget.addWidget(SelectCalibrationTypeScreen(self))
        screen_nav.append("calib_config")

        self.stacked_widget.addWidget(DwellCalibrateConfigScreen(self))
        screen_nav.append("dwell_calib_config")

        self.stacked_widget.addWidget(GestureCalibrateConfigScreen(self))
        screen_nav.append("gesture_calib_config")

        self.stacked_widget.addWidget(KeyboardConfigScreen(self))
        screen_nav.append("keyboard_config")

        self.stacked_widget.addWidget(GridConfigScreen(self))
        screen_nav.append("grid_config")

        self.stacked_widget.addWidget(CursorConfigScreen(self))
        screen_nav.append("cursor_config")

        self.stacked_widget.addWidget(SelectRecordTypeScreen(self))
        screen_nav.append("record_config")

        self.stacked_widget.addWidget(RecordConfigScreen(self))
        screen_nav.append("random_record_config")

        self.stacked_widget.addWidget(CycleRecordConfigScreen(self))
        screen_nav.append("cycle_record_config")

        self.stacked_widget.addWidget(GestureRecordConfigScreen(self))
        screen_nav.append("gesture_record_config")

        self.stacked_widget.addWidget(CalibrateProgressScreen(self))
        screen_nav.append("calib_progress")

        self.stacked_widget.addWidget(AppScreen(self))
        screen_nav.append("app")

        self.screen_nav = {name: idx for idx, name in enumerate(screen_nav)}
        self.setCentralWidget(self.stacked_widget)

        # Optionally quickly navigate to a screen for development/ debugging
        if init_screen:
            self._quick_navigate(init_screen)

        # To register an app callback for new events from the server
        self._app_on_new_event = None

    def on_new_event(self, *args, **kwargs):
        if self._app_on_new_event:
            self._app_on_new_event(*args, **kwargs)

    def on_inference_ready(self, *args):
        print("on_inference_ready")

    def _quick_navigate(self, init_screen):
        assert isinstance(init_screen, str)
        args = init_screen.split(".", maxsplit=1)
        name = args[0]
        try:
            index = self.change_screen(name)
            screen = self.stacked_widget.widget(index)
        except KeyError:
            rich.print(f'[red]Invalid screen name: "{name}"[/red]')
        if (
            len(args) > 1
            and args[1].lower() == "app"
            and hasattr(screen, "start_app")
        ):
            # Schedule the app to start almost immediately after
            # the main application has booted up
            QTimer.singleShot(200, screen.start_app)

    def closeEvent(self, event):
        print("Shutting down...")
        self.stop_app()
        super().closeEvent(event)

    def moveEvent(self, event):
        """
        New coords equivalent to geometry.x() and geometry.y().
        Takes into account the space occupied by window manager reserved areas
        such as task bars and system menus (at least in Ubuntu).
        """
        # print(event, self.geometry())
        super().moveEvent(event)

    def resizeEvent(self, event):
        """
        New coords equivalent to geometry.width() and geometry.height().
        Excludes the size of the window frame.
        """
        # print(event, self.geometry())
        super().resizeEvent(event)

    def goto_home_screen(self):
        self.change_screen("home")

    def change_screen(self, name, fullscreen=None):

        # Force stop app or calibration if moving away from those screens
        if name != "app":
            self.stop_app()
        if name != "calib_progress":
            self.stop_calib_progress()

        # Find screen object
        index = self.screen_nav[name]
        screen = self.stacked_widget.widget(index)

        # Update screen state if necessary
        if name == "home":
            screen.auto_disable_buttons()
        if isinstance(screen, ModelListMixin):
            screen.refresh_model_list()

        # Important to avoid visual glitches when the Qt event queue might
        # have some heavy lifting to do (e.g. starting/stopping server)
        QApplication.processEvents()

        # Change to given screen and return its index
        self.stacked_widget.setCurrentIndex(index)

        # Set fullscreen mode
        if fullscreen is None:
            # Default behavior is to only show apps in fullscreen
            fullscreen = name == "app"
        self.toggle_fullscreen(fullscreen)

        return index

    def toggle_fullscreen(self, toggle):
        if toggle:
            self.setWindowState(Qt.WindowFullScreen)
        else:
            self.setWindowState(self.windowState() & ~Qt.WindowFullScreen)

    def start_app(self, app):

        # Change to app screen
        index = self.change_screen("app", fullscreen=app.fullscreen)

        # Kick off the app
        app_screen = self.stacked_widget.widget(index)
        app_screen.start_app(app)

        # Hacky way to pass server events to app
        self._app_on_new_event = app.on_new_event

    def stop_app(self):

        # Reset server event handler
        self._app_on_new_event = None

        # Stop the app
        idx = self.screen_nav["app"]
        app_screen = self.stacked_widget.widget(idx)
        app_screen.stop_app()

    def start_calib_progress(self):

        # Change to calibration progress screen
        index = self.change_screen("calib_progress")
        prog_screen = self.stacked_widget.widget(index)
        prog_screen.reset_progress()
        prog_queue = prog_screen.start_queue_listener()

        return prog_queue

    def stop_calib_progress(self):
        index = self.screen_nav["calib_progress"]
        prog_screen = self.stacked_widget.widget(index)
        prog_screen.stop_queue_listener()
        self.bridge.stop_calibrate.emit({}, [])


def set_palette(app):

    # Iterate through QPalette.ColorRole to print each color name/value
    # palette = app.palette()
    # print("--- Application Palette Colors ---")
    # for role in QPalette.ColorRole:
    #     # Skip invalid or obsolete roles if necessary, or just query color
    #     color = palette.color(QPalette.Active, role)
    #     print(f"{role.name}: {color.name()}")

    palette = QPalette()
    palette.setColor(QPalette.Accent, QColor.fromString("#308cc6"))
    palette.setColor(QPalette.AlternateBase, QColor.fromString("#ececec"))
    palette.setColor(QPalette.Base, QColor.fromString("#fcfcfc"))
    palette.setColor(QPalette.BrightText, QColor.fromString("#ffffff"))
    palette.setColor(QPalette.Button, QColor.fromString("#fcfcfc"))
    palette.setColor(QPalette.ButtonText, QColor.fromString("#000000"))
    palette.setColor(QPalette.Dark, QColor.fromString("#dddddd"))
    palette.setColor(QPalette.Highlight, QColor.fromString("#e95420"))
    palette.setColor(QPalette.HighlightedText, QColor.fromString("#ffffff"))
    palette.setColor(QPalette.Light, QColor.fromString("#ffffff"))
    palette.setColor(QPalette.Link, QColor.fromString("#0000ff"))
    palette.setColor(QPalette.LinkVisited, QColor.fromString("#ff00ff"))
    palette.setColor(QPalette.Mid, QColor.fromString("#ffffff"))
    palette.setColor(QPalette.Midlight, QColor.fromString("#ffffff"))
    palette.setColor(QPalette.NoRole, QColor.fromString("#000000"))
    palette.setColor(QPalette.PlaceholderText, QColor.fromString("#646464"))
    palette.setColor(QPalette.Shadow, QColor.fromString("#0d0d0d"))
    palette.setColor(QPalette.Text, QColor.fromString("#000000"))
    palette.setColor(QPalette.ToolTipBase, QColor.fromString("#ffffdc"))
    palette.setColor(QPalette.ToolTipText, QColor.fromString("#000000"))
    palette.setColor(QPalette.Window, QColor.fromString("#fcfcfc"))
    palette.setColor(QPalette.WindowText, QColor.fromString("#000000"))
    app.setPalette(palette)


def sigint_handler(*args):
    QApplication.quit()  # qApp.quit()


class DemoProgram(ServerMixin, MainProgram):
    def get_arg_parser(self):

        parser = argparse.ArgumentParser("eyetek-demo")
        parser.add_argument(
            "-a",
            "--advanced",
            action="store_true",
            help="enable advanced and experimental features",
        )
        parser.add_argument(
            "--auto-save-records",
            action="store_true",
            help="save recorded data to app directory without prompting",
        )
        parser.add_argument(
            "--plugins",
            type=str,
            help="Eyetek server plugins "
            "(comma-separated list of plugin class paths)",
        )
        add_public_argument(parser)
        parser.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="enable verbose output",
        )
        parser.add_argument("--version", action="version", version=__version__)

        return parser

    def run(self, zmq_mgr, args=None):

        # Assert single instance of server running
        self.single_instance()

        # Validate server plugins
        plugins = args.plugins
        if plugins:
            try:
                plugins = validate_plugins(plugins)
            except OSError as e:
                raise BadInput(e)

        warn_if_public(args.public)
        server_mgr = self.init_server_manager(
            public=args.public,
            # cameras=,
            # model_path=,
            # landmark_kwargs=
            # inference_kwargs=
            broadcast_video=True,
            plugins=plugins,
        )

        signal.signal(signal.SIGINT, sigint_handler)
        app = QApplication([])

        # Enforce "light" mode at all times
        set_palette(app)

        win = MainWindow(
            zmq_mgr,
            server_mgr,
            advanced=args.advanced,
            auto_save_records=args.auto_save_records,
        )
        win.resize(800, 400)

        # Start SignalBridge loop, connecting server to Qt window
        self.start_thread(
            SignalBridgeLoop,
            bridge=win.bridge,
            subscribe=dict(  # subscribe to all position and gesture events
                raw_position=True,
                raw_gesture=True,
                position=True,
                gesture=True,
            ),
        )

        win.show()
        return app.exec()


def main():
    mp.set_start_method("spawn")
    prog = DemoProgram()
    sys.exit(prog())
