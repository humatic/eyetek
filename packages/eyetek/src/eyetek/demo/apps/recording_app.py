import math
import numpy as np
import pathlib
import time

from PySide6.QtWidgets import QFileDialog

from ..utils import get_abs_origin
from .base_app import BaseCameraApp
from .common import CenteredTextMixin, TargetMixin, LOCATION_OPTIONS


DEFAULT_DWELL = 2.5
DEFAULT_TRANSIT = 0.7
DEFAULT_COUNTDOWN = 3

DEFAULT_LAMBDA_X = 2  # wavelength in seconds
DEFAULT_LAMBDA_Y = 5


def bezier(t):
    """
    For ease-in-ease-out transition animations.
    Takes t in [0, 1] and returns x in [0, 1].
    """
    return t * t * (3 - 2*t)


def lcm(a, b):
    """Least common multiple"""
    return abs(a*b) // math.gcd(a, b)


class BaseRecordingApp(CenteredTextMixin, TargetMixin, BaseCameraApp):

    def __init__(
            self,
            *args,
            countdown=DEFAULT_COUNTDOWN,
            **kwargs
            ):
        kwargs['cam_kwargs'] = dict(face=True, pose=True, auto_clear=False)
        super().__init__(*args, **kwargs)

        self.countdown = int(countdown)

        # For inclusion with meta info
        self.settings_dict = {
            'fullscreen': self.fullscreen,
            }

        # self.screen_params = None

        self.start_time = None
        self.stop_time = None

        self.countdown_done = self.countdown <= 0

    # def start(self):
    #     self.screen_params = get_screen_params()
    #     super().start()

    def get_meta_data(self):
        return {
            'platform': dict(self.platform_info),
            'screen': dict(self.screen_params),
            'settings': dict(self.settings_dict),
            }

    def get_output_file_name(self):
        return 'record_%i.npz' % time.time()

    def finalize(self):
        print('Finalizing')
        results = self.results.get_all(clear=True)

        # Only record data within start-stop range
        results = {
            t: d for t, d in results.items()
            if self.start_time <= t and t < self.stop_time}

        # Open a file dialog
        init_name = self.get_output_file_name()
        init_path = str(pathlib.Path.home() / init_name)
        file_path, _ = QFileDialog.getSaveFileName(
            self.main_window, 'Save File', init_path)

        # Save results
        if file_path:
            meta = self.get_meta_data()
            self.save_results(file_path, results, meta)

        # Go to home screen
        self.main_window.goto_home_screen()

    def render_countdown(self, widget, painter):

        td = (self.get_time_ms() - self.start_time) / 1000
        if td >= self.countdown:
            self.countdown_done = True
            return

        text = str(self.countdown - int(td))
        self.render_centered_text(widget, painter, text, large=True)

    def stop_animation(self):
        self.stop_time = self.get_time_ms()
        self.emit_finalize_signal()

    def render_init(self, widget, painter):

        # Return immediately if procedure complete
        if self.stop_time is not None:
            return True

        # Wait for camera and detector to come online
        if self.start_time is None:
            if self.camera_ready:
                print('Camera ready')
                self.start_time = self.get_time_ms()
            else:
                self.render_acquiring_camera(widget, painter)
                return True

        # Wait for countdown to finish
        if not self.countdown_done:
            self.render_countdown(widget, painter)
            if self.countdown_done:
                print('Countdown done')
                self.results.clear()
                self.start_time = self.get_time_ms()  # reset
            else:
                return True

        return False

    def render(self, widget, painter):
        raise NotImplementedError


class RecordingApp(BaseRecordingApp):

    DEFAULT_DWELL = DEFAULT_DWELL
    DEFAULT_TRANSIT = DEFAULT_TRANSIT
    LOCATION_OPTIONS = LOCATION_OPTIONS

    def __init__(
            self,
            *args,
            dwell=DEFAULT_DWELL,
            transit=DEFAULT_TRANSIT,
            **kwargs
            ):
        super().__init__(*args, **kwargs)

        self.dwell = dwell
        self.transit = transit

        # For inclusion with meta info
        self.settings_dict.update(
            rows=self.target_rows,
            cols=self.target_cols,
            repeat=self.target_repeat,
            dwell=self.dwell,
            transit=self.transit,
            )

    def render(self, widget, painter):

        if self.render_init(widget, painter):
            return

        # Compute target
        t = (self.get_time_ms() - self.start_time) / 1000
        td = self.dwell + self.transit
        k = int(t / td)
        kmod = t % td
        n_targs = len(self.targets)

        # Get current dwell location
        if k < n_targs:
            loc = self.targets[k]
        else:
            self.stop_animation()
            return

        min_size = 8
        max_size = 32

        # Get next location if it's time to move
        if kmod < self.dwell:
            ratio = kmod / self.dwell
            size = (1 - ratio) * max_size + ratio * min_size
            moving = False
        else:
            if k+1 < n_targs:
                loc2 = self.targets[k+1]
                u = (kmod - self.dwell) / self.transit
                v = bezier(u)
                loc = (1-v)*loc + v*loc2
                ratio = min(1, 1.8 * u)
                size = ratio * max_size + (1 - ratio) * min_size
                moving = True
            else:
                self.stop_animation()
                return

        loc = (
            loc[0] * widget.width(),
            loc[1] * widget.height())

        # Draw target
        self.draw_target(painter, loc, size)

        # Set context
        self.set_context({
            'origin': get_abs_origin(self.main_window, widget),
            'target': loc,
            'moving': moving,
        })


class CycleRecordingApp(BaseRecordingApp):

    DEFAULT_LAMBDA_X = DEFAULT_LAMBDA_X
    DEFAULT_LAMBDA_Y = DEFAULT_LAMBDA_Y

    def __init__(
            self,
            *args,
            lambda_x=DEFAULT_LAMBDA_X,
            lambda_y=DEFAULT_LAMBDA_Y,
            **kwargs
            ):
        super().__init__(*args, **kwargs)

        self.lambda_x = int(lambda_x)
        self.lambda_y = int(lambda_y)
        self.duration = lcm(self.lambda_x, self.lambda_y) * self.target_repeat
        self.settings_dict.update(
            repeat=self.target_repeat,
            lambda_x=self.lambda_x,
            lambda_y=self.lambda_y,
            duration=self.duration,
            )

    def render(self, widget, painter):

        if self.render_init(widget, painter):
            return

        # Compute target
        t = (self.get_time_ms() - self.start_time) / 1000

        size = 32

        if t >= self.duration:
            self.stop_animation()
            return

        ang = 2*np.pi*t
        x = (1 + np.cos(ang / self.lambda_x)) / 2
        y = (1 + np.sin(ang / self.lambda_y)) / 2
        loc = (
            x * (widget.width() - size) + size/2,
            y * (widget.height() - size) + size/2,
            )

        # Draw target
        self.draw_target(painter, loc, size)

        # Set context
        self.set_context({
            'origin': get_abs_origin(self.main_window, widget),
            'target': loc,
            'moving': True,
        })
