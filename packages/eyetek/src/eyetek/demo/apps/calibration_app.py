import logging
import numpy as np
import os
import rich
import shutil
import time

from eyetek.common.system import get_calib_dir
from eyetek.server.assets import get_base_model_path
from eyetek.server.dwell import (
    DEFAULT_DWELL_TIME,
    DEFAULT_ACT_THRESH,
    DEFAULT_WINDOW_DUR,
    DEFAULT_VEL_SCALE_0,
    DEFAULT_VEL_SCALE_1,
    DEFAULT_EWMA_ALPHA,
    )
from eyetek.server.utils import EWMA
from ..utils import get_abs_origin
from .base_app import TRACK_MODE_EYES
from .common import DwellTargetArtist
from .recording_app import BaseRecordingApp, RecordingApp


logger = logging.getLogger(__name__)


class CalibrationApp(RecordingApp):

    def finalize(self):
        print('Finalizing')
        results = self.results.get_all(clear=True)

        # Only record data within start-stop range
        results = {
            t: d for t, d in results.items()
            if self.start_time <= t and t < self.stop_time}

        # Open a file dialog
        file_name = self.get_output_file_name()
        file_path = os.path.join(get_calib_dir(), file_name)

        # Save results
        self.save_results(file_path, results)

        # Kick off calibration and go to progress screen
        self.main_window.start_calib(file_path)


class DwellCalibrationApp(BaseRecordingApp):

    DEFAULT_DWELL_TIME = DEFAULT_DWELL_TIME
    DEFAULT_ACT_THRESH = DEFAULT_ACT_THRESH
    DEFAULT_WINDOW_DUR = DEFAULT_WINDOW_DUR
    DEFAULT_VEL_SCALE_0 = DEFAULT_VEL_SCALE_0
    DEFAULT_VEL_SCALE_1 = DEFAULT_VEL_SCALE_1
    DEFAULT_EWMA_ALPHA = DEFAULT_EWMA_ALPHA

    DEFAULT_RESET_TIME = 0.5
    DEFAULT_REPEAT = 1

    def __init__(
            self,
            *args,
            dwell_time=DEFAULT_DWELL_TIME,
            act_thresh=DEFAULT_ACT_THRESH,
            window_dur=DEFAULT_WINDOW_DUR,
            vel_scale_0=DEFAULT_VEL_SCALE_0,
            vel_scale_1=DEFAULT_VEL_SCALE_1,
            ewma_alpha=DEFAULT_EWMA_ALPHA,
            reset_time=DEFAULT_RESET_TIME,
            repeat=DEFAULT_REPEAT,
            **kwargs
            ):

        # For dwell calibration, we need the base model to perform some of the
        # initial number crunching.
        rich.print('[green]Loading base model[/green]')
        kwargs['model_path'] = get_base_model_path()

        # Track all face data
        kwargs['cam_kwargs'] = dict(face=True, pose=False, auto_clear=False)

        # Set dwell parameters
        dwell_kwargs = dict(
            dwell_time=dwell_time,
            act_thresh=act_thresh,
            window_dur=window_dur,
            vel_scale_0=vel_scale_0,
            vel_scale_1=vel_scale_1,
            ewma_alpha=ewma_alpha,
            )
        rich.print('Dwell kwargs:', dwell_kwargs)
        kwargs['dwell_kwargs'] = dwell_kwargs

        # Ignore head position data when filtering for dwell events
        kwargs['track_mode'] = TRACK_MODE_EYES

        # Disable smoothing during inferencing
        kwargs['smoothing'] = False

        super().__init__(*args, **kwargs)

        self.dwell_time = dwell_time

        self.reset_time = reset_time
        self.repeat = repeat

        # For inclusion with meta info
        self.settings_dict.update(
            repeat=self.repeat,
            **dwell_kwargs,
            )

        self.targets = np.array([
            [0, 0],
            [1, 0],
            [0, 1],
            [1, 1],
            ], dtype=float)
        self.targ_id = 0

        self.dwell_grace = 0
        self.ignore_until = 0
        self.activated = False

        self.target_artist = DwellTargetArtist()

        self.target_scale_ewma = EWMA(0.8)

    def move_target(self):
        self.activated = False
        self.dwell_grace = 0
        self.targ_id += 1
        self.pred_to_curs.reset_dwell()
        self.ignore_until = time.time() + self.reset_time
        self.target_scale_ewma.value = 1  # full size

    def render(self, widget, painter):

        if self.stop_time is not None:
            return

        # Wait for camera and detector to come online
        if not self.camera_ready:
            self.render_acquiring_camera(widget, painter)
            return

        if self.targ_id >= self.repeat * len(self.targets):
            self.stop_animation()
            return

        # Get latest dwell data
        if time.time() < self.ignore_until:
            # Ignoring whatever accidental dwells between transitions,
            # giving time to use to move eyes to new location
            pred, xy, dwell = None, None, None
        else:
            pred = self.get_latest_pred()
            xy, dwell = self.pred_to_curs(pred, widget, dwell=True)

        loc = self.targets[self.targ_id % len(self.targets)]

        W, H = widget.width(), widget.height()

        r = self.target_artist.outer_r
        x = max(r+10, min(W-r-10, W*loc[0]))
        y = max(r+10, min(H-r-10, H*loc[1]))
        loc = (x, y)
        scale = 1
        should_move_target = False

        if dwell is not None:
            # print('dwell=%0.4f, t=%0.3f' % (dwell, time.time()))
            scale = 1 - dwell

            if self.activated:
                if self.dwell_grace > 0:
                    self.dwell_grace -= 1
                else:
                    should_move_target = True
            elif dwell >= 1:
                # Dwell newly activated
                self.dwell_grace = 10
                self.activated = True

        else:
            # No dwell target, probably due to no inferencing
            pass

        # Draw target
        scale = self.target_scale_ewma(scale)
        self.target_artist.draw(painter, loc, scale)

        # Publish target
        origin = get_abs_origin(self.main_window, widget)
        self.send_target_event(origin=origin, coord=loc)

        # Move target to next if needed
        if should_move_target:
            self.move_target()

    def finalize(self):

        # Wait for recorder to finish
        self.wait_until_recorder_done()

        rich.print('[bold]Starting finetuner[/bold]')

        # Open a file dialog
        out_path = self.get_record_path()

        # Move output results to calibration directory
        calib_dir = get_calib_dir()
        try:
            shutil.move(out_path, calib_dir)
        except OSError as e:
            logger.error(e)

        data_path = os.path.join(calib_dir, os.path.basename(out_path))
        assert os.path.isdir(data_path)

        # Go to progress screen and start progress listener
        prog_queue = self.main_window.start_calib_progress()

        # Kick off finetuner
        self.bridge.start_calibrate.emit(dict(
            data_paths=data_path,
            out_model_path=calib_dir,
            filter_kwargs=dict(
                window_dur=self.dwell_time,
                # err_thresh=None,
                # err_quant=0.7,
                ),
            prog_queue=prog_queue,
            ), [])
