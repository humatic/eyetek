import logging
import math
import numpy as np
import os
import pathlib
import shutil
import time

# from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QPen, QColor
from PySide6.QtWidgets import QFileDialog

from eyetek.common import get_now_ms
from ..utils import get_abs_origin, get_screen_params
from .base_app import BaseApp
from .common import (
    CenteredTextArtist,
    CenteredTextMixin,
    TargetMixin,
    LOCATION_OPTIONS)


logger = logging.getLogger(__name__)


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
    """Least common multiple."""
    return abs(a*b) // math.gcd(a, b)


def countdown_text(t):
    """Return text version of decreasing timer."""
    return str(math.ceil(t))


class BaseRecordingApp(CenteredTextMixin, BaseApp):

    def __init__(
            self,
            *args,
            countdown=DEFAULT_COUNTDOWN,
            auto_save_records=False,
            **kwargs
            ):
        super().__init__(*args, **kwargs)
        self.auto_save_records = auto_save_records

        self.countdown = max(0, int(countdown))

        # For inclusion with meta info
        self.settings_dict = {
            'fullscreen': self.fullscreen,
            }

        self.start_time = None
        self.stop_time = None
        self.countdown_done = self.countdown <= 0

        # For capturing output path
        self._start_record_results = []

        # For measuring target velocity
        self._targ_vel_vars = None

    @property
    def recorder_ready(self):
        # Return true iff all cameras are streaming and recorder is working
        mgr = self.server_mgr
        return mgr.is_streaming and mgr.is_recording

    def start(self):
        super().start()  # start stream from server

        # Gather extra context for recording
        extra = dict(
            screen=get_screen_params(),
            settings=dict(self.settings_dict),
            )

        # Kick off recording
        self.bridge.start_record.emit(
            dict(extra=extra), self._start_record_results)

    def wait_until_recorder_done(self):
        """Wait for recorder to finish."""
        while self.server_mgr.is_recording:
            time.sleep(0.05)

    def get_record_path(self):
        results = self._start_record_results
        if not results:
            raise RuntimeError('Empty result')
        assert isinstance(results, list) and len(results) == 1
        return results[0]

    def finalize(self):

        # Wait for recorder to finish
        self.wait_until_recorder_done()

        # Open a file dialog
        if not self.auto_save_records:
            out_path = self.get_record_path()
            init_name = os.path.basename(out_path)
            init_path = str(pathlib.Path.home() / init_name)
            new_path, _ = QFileDialog.getSaveFileName(
                self.main_window, 'Save File', init_path)

            # Move output results
            if new_path:
                try:
                    shutil.move(out_path, new_path)
                except OSError as e:
                    logger.error(e)

        # Go to home screen
        self.main_window.goto_home_screen()

    def render_countdown(self, widget, painter):

        td = (get_now_ms() - self.start_time) / 1000
        if td >= self.countdown:
            self.countdown_done = True
            return

        text = countdown_text(self.countdown - td)
        # text = str(self.countdown - int(td))
        self.render_centered_text(widget, painter, text, large=True)

    def stop_animation(self):
        self.stop_time = get_now_ms()

        # Signal server to stream and recorder
        self.bridge.stop_stream.emit({}, [])

        # Finalize recording
        self.emit_finalize_signal()

    def render_init(self, widget, painter):

        # Return immediately if procedure complete
        if self.stop_time is not None:
            return True

        # Wait for camera and detector to come online
        if self.start_time is None:
            if self.recorder_ready:
                self.start_time = get_now_ms()
            else:
                self.render_acquiring_camera(widget, painter)
                return True

        # Recorder is now working. Start countdown and wait for it to finish.
        # This will result in a few extra seconds of recording, but that's ok.
        if not self.countdown_done:
            self.render_countdown(widget, painter)
            if self.countdown_done:
                self.start_time = get_now_ms()  # reset
            else:
                return True

        return False

    def get_target_vel(self, loc):

        # Compute target velocity
        t = time.perf_counter()
        if self._targ_vel_vars is None:
            vel = (0, 0)  # zero velocity
        else:
            loc0, t0 = self._targ_vel_vars
            td = t - t0
            vel = (
                (loc[0] - loc0[0]) / td,
                (loc[1] - loc0[1]) / td,
                )
        self._targ_vel_vars = loc, t

        return vel


class RecordingApp(TargetMixin, BaseRecordingApp):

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
        t = (get_now_ms() - self.start_time) / 1000
        td = self.dwell + self.transit
        k = int(t / td)
        kmod = t - (k*td)  # note: don't use modulus (rounding errors)
        n_targs = len(self.targets)

        # Get current dwell location
        if k < n_targs:
            loc = self.targets[k]
        else:
            self.stop_animation()
            return
        # print(f'td={td}, n_targs={n_targs}, t={t}, k={k}, kmod={kmod}')

        min_size = 8
        max_size = 32

        # Get next location if it's time to move
        if kmod < self.dwell:
            ratio = kmod / self.dwell
            size = (1 - ratio) * max_size + ratio * min_size
        else:
            if k+1 < n_targs:
                loc2 = self.targets[k+1]
                u = (kmod - self.dwell) / self.transit
                v = bezier(u)
                loc = (1-v)*loc + v*loc2
                ratio = min(1, 1.8 * u)
                size = ratio * max_size + (1 - ratio) * min_size
            else:
                self.stop_animation()
                return

        loc = (loc[0] * widget.width(), loc[1] * widget.height())

        # Draw target
        self.draw_target(painter, loc, size)

        # Publish targets
        origin = get_abs_origin(self.main_window, widget)
        vel = self.get_target_vel(loc)
        self.send_target_event(origin=origin, coord=loc, vel=vel)


class CycleRecordingApp(TargetMixin, BaseRecordingApp):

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
        t = (get_now_ms() - self.start_time) / 1000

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

        # Publish targets
        origin = get_abs_origin(self.main_window, widget)
        vel = self.get_target_vel(loc)
        self.send_target_event(origin=origin, coord=loc, vel=vel)


class GestureRecordingApp(TargetMixin, BaseRecordingApp):

    GESTURE_MODES = ['right', 'left', 'up', 'down']
    DEFAULT_GESTURE_MODE = 'right'
    DEFAULT_PAUSE_DUR = 2
    DEFAULT_GEST_DUR = 1.5

    # Each pause lasts pause_dur scaled by a random factor in
    # [1 - jitter, 1 + jitter], so the user can't anticipate the rhythm
    DEFAULT_PAUSE_JITTER = 0.2

    def __init__(
            self,
            *args,
            gesture_mode=DEFAULT_GESTURE_MODE,
            pause_dur=DEFAULT_PAUSE_DUR,
            gest_dur=DEFAULT_GEST_DUR,
            pause_jitter=DEFAULT_PAUSE_JITTER,
            **kwargs
            ):
        super().__init__(*args, **kwargs)

        self.color1 = QColor.fromHsvF(1, 1, 0.1)  # very dark red
        self.color2 = QColor.fromHsvF(1, 0.4, 1)  # very light red
        self.target_border_pen = QPen(QBrush(self.color1), 4)
        self.target_fill_brush = QBrush(self.color2)

        self._target_text_artist = CenteredTextArtist(size=48, bold=True)
        self._target_size = 64

        assert gesture_mode in self.GESTURE_MODES
        self.gesture_mode = gesture_mode
        self.pause_dur = pause_dur
        self.gest_dur = gest_dur
        self.pause_jitter = min(max(pause_jitter, 0), 0.9)

        # Pause before each repetition, and when each repetition starts
        # (including its pause)
        rng = np.random.default_rng()
        scales = rng.uniform(
            1 - self.pause_jitter, 1 + self.pause_jitter, self.target_repeat)
        self._pauses = self.pause_dur * scales
        self._rep_starts = np.concatenate(
            [[0], np.cumsum(self._pauses + self.gest_dur)])

        self.settings_dict.update(
            repeat=self.target_repeat,
            mode=self.gesture_mode,
            pause_dur=self.pause_dur,
            gest_dur=self.gest_dur,
            pause_jitter=self.pause_jitter,
            pauses=[round(float(p), 3) for p in self._pauses],
            )

        self._period_start = None

    def draw_target_text(self, painter, pos, text):
        self._target_text_artist.draw_text(
            painter, text, pos=pos, color=self.color1)

    def render(self, widget, painter):

        # Return immediately if procedure complete
        if self.stop_time is not None:
            return

        # Wait for camera and detector to come online
        if self.start_time is None:
            if self.recorder_ready:
                self.start_time = get_now_ms()
            else:
                self.render_acquiring_camera(widget, painter)
                return

        gest_dur = self.gest_dur

        targ_text = ''
        x = 0

        if not self.countdown_done:
            td = (get_now_ms() - self.start_time) / 1000
            if td >= self.countdown:
                self.countdown_done = True
            else:
                targ_text = countdown_text(
                    self._pauses[0] + self.countdown - td)

        if self.countdown_done:

            if self._period_start is None:
                self._period_start = time.perf_counter()
                t = 0
            else:
                t = time.perf_counter() - self._period_start

            # Stop process after certain number of repetitions
            if t >= self._rep_starts[-1]:
                self.stop_animation()
                return

            # Time within the current repetition (pause, then gesture)
            k = np.searchsorted(self._rep_starts, t, side='right') - 1
            t = t - self._rep_starts[k]
            pause_dur = self._pauses[k]
            if t < pause_dur:
                targ_text = countdown_text(pause_dur - t)
            else:
                t0 = t - pause_dur
                x = 0.5 - np.cos(2 * np.pi * t0 / gest_dur) / 2
                x = x**2

        mode = self.gesture_mode
        if mode == 'right':
            x, y = x, 0.5
        elif mode == 'left':
            x, y = 1-x, 0.5
        elif mode == 'up':
            x, y = 0.5, 1-x
        elif mode == 'down':
            x, y = 0.5, x

        size = self._target_size
        pad = 1.66 * size
        loc = (
            x * (widget.width() - 2*pad) + pad,
            y * (widget.height() - 2*pad) + pad,
            )

        # Draw target
        self.draw_target(painter, loc, size)
        if targ_text:
            self.draw_target_text(painter, loc, targ_text)

        # Publish targets
        origin = get_abs_origin(self.main_window, widget)
        vel = self.get_target_vel(loc)
        self.send_target_event(origin=origin, coord=loc, vel=vel)
