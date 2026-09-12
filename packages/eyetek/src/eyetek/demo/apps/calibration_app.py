import numpy as np
import os
import rich
import time

from collections import OrderedDict

from eyetek.common.system import get_calib_dir
from eyetek.server.assets import get_base_model_path
from eyetek.server.dwell import (
    DEFAULT_DWELL_TIME,
    DEFAULT_ERR_THRESH,
    DEFAULT_RESET_TIME,
    DEFAULT_E_ALPHA,
    DEFAULT_E_BETA,
    )
from ..utils import get_abs_origin
from .base_app import TRACK_MODE_EYES
from .common import DwellTargetArtist
from .recording_app import BaseRecordingApp, RecordingApp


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
    DEFAULT_ERR_THRESH = DEFAULT_ERR_THRESH
    DEFAULT_RESET_TIME = DEFAULT_RESET_TIME
    DEFAULT_E_ALPHA = DEFAULT_E_ALPHA
    DEFAULT_E_BETA = DEFAULT_E_BETA
    DEFAULT_REPEAT = 1

    def __init__(
            self,
            *args,
            dwell_time=DEFAULT_DWELL_TIME,
            err_thresh=DEFAULT_ERR_THRESH,
            reset_time=DEFAULT_RESET_TIME,
            e_alpha=DEFAULT_E_ALPHA,
            e_beta=DEFAULT_E_BETA,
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
            err_thresh=err_thresh,
            reset_time=reset_time,
            e_alpha=e_alpha,
            e_beta=e_beta,
            )
        kwargs['dwell_kwargs'] = dwell_kwargs

        # Ignore head position data when filtering for dwell events
        kwargs['track_mode'] = TRACK_MODE_EYES

        # Disable smoothing during inferencing
        kwargs['smoothing'] = False

        super().__init__(*args, **kwargs)

        self.dwell_time = dwell_time
        self.reset_time = reset_time
        self.err_thresh = err_thresh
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

        self.dwell_results = OrderedDict()  # uid -> (loc, err)
        self.dwell_grace = 0
        self.ignore_until = 0
        self.activated = False

        self.stopped = False

        self.target_artist = DwellTargetArtist()

    def move_target(self):
        self.activated = False
        self.dwell_grace = 0
        self.targ_id += 1
        self.pred_to_curs.reset_dwell()
        self.ignore_until = time.time() + 1.5

    def render(self, widget, painter):

        # Wait for camera and detector to come online
        if not self.camera_ready:
            self.render_acquiring_camera(widget, painter)
            return

        if self.stopped:
            return

        if self.targ_id >= self.repeat * len(self.targets):
            self.stopped = True
            self.emit_finalize_signal()
            return

        # return self.target_artist.draw_demo(painter)

        # Get latest dwell data
        pred = self.get_latest_pred()
        xy, dwell = self.pred_to_curs(pred, widget, dwell=True)

        loc = self.targets[self.targ_id % len(self.targets)]

        W, H = widget.width(), widget.height()

        r = self.target_artist.outer_r
        x = max(r+10, min(W-r-10, W*loc[0]))
        y = max(r+10, min(H-r-10, H*loc[1]))
        loc = (x, y)
        scale = 1

        if time.time() < self.ignore_until:
            # Ignoring whatever accidental dwells between transitions,
            # giving time to use to move eyes to new location

            # TODO: make the visual transition less abrupt
            pass
        elif dwell:
            print('e=%0.4f a=%0.2f n=%i %s' % (dwell.err, dwell.act, dwell.n, dwell.uid or ''))  # noqa: E501
            scale = 1 - dwell.act

            if dwell.uid:
                new_result = (dwell.loc, dwell.err)
                old_result = self.dwell_results.get(dwell.uid)
                if old_result is None:
                    self.dwell_results[dwell.uid] = new_result
                    self.dwell_grace = 10
                    self.activated = True
                elif self.activated:
                    if new_result[1] < old_result[1]:
                        self.dwell_results[dwell.uid] = new_result
                    self.dwell_grace -= 1

            elif self.activated:
                self.move_target()

            if self.activated and self.dwell_grace <= 0:
                self.move_target()

        else:
            # No dwell target, probably due to no inferencing
            pass

        # Draw target
        self.target_artist.draw(painter, loc, scale)

        # Publish target
        origin = get_abs_origin(self.main_window, widget)
        self.send_target_event(origin=origin, coord=loc)

    def finalize(self):
        print('Finalizing')
        # rich.print(self.dwell_results)

        # TODO: context was originally set like this:
        # self.set_context({
        #     'origin': get_abs_origin(self.main_window, widget),
        #     'target': loc,
        #     'moving': False,
        #     'activated': self.activated,
        #     'dwell_uid': dwell and dwell.uid,
        #     'dwell_err': dwell and dwell.err,
        # })
        # But now it will be recorded seperately from the events stream.
        # The data loader for calibration will now be responsible for the
        # following dwell filtering.

        results = self.results.get_all(clear=True)

        # Filter out events without context data
        results = {t: d for t, d in results.items() if 'activated' in d}

        # Find first occurence of each dwell event
        events = {}
        for t, d in results.items():
            uid = d['dwell_uid']
            t_old = events.get(uid, None)
            if t_old is None or t < t_old:
                events[uid] = t
        rich.print(f'{len(events)} dwell locations saved', list(events.keys()))

        # Infer dwell start times to produce time ranges for each event
        events = [(uid, t-self.dwell_time, t) for uid, t in events.items()]

        # Only record results that meaningfully contribute to events
        def filter_(item):
            t, d = item
            if d.get('activated') and d['dwell_err'] <= self.err_thresh:
                # Result happened within a grace period (after dwell starts)
                return True
            for _, t0, t1 in events:
                if t0 <= t <= t1:
                    # Result happened within a dwell period
                    return True
            return False
        results = dict(filter(filter_, results.items()))

        # Open a file dialog
        file_name = self.get_output_file_name()
        file_path = os.path.join(get_calib_dir(), file_name)

        # Save results
        meta = self.get_meta_data()
        self.save_results(file_path, results, meta)

        # Kick off calibration and go to progress screen
        self.main_window.start_calib(file_path)
