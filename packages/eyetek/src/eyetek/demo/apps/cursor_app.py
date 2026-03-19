import numpy as np
import os
import time

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QPen, QBrush, QRadialGradient, QColor

# from ..model.dwell import (
#     # DEFAULT_DWELL_TIME,
#     # DEFAULT_ERR_THRESH,
#     # DEFAULT_RESET_TIME,
#     # DEFAULT_E_ALPHA,
#     # DEFAULT_E_BETA,
#     )
from ..utils import get_abs_origin, get_screen_ppcm

from .base_app import BaseModelApp
from .common import TargetMixin, CenteredTextMixin, DwellTargetArtist


TRACK_MODE_BOTH = 'Head + Eyes'
TRACK_MODE_HEAD = 'Head'
TRACK_MODE_EYES = 'Eyes'
TRACK_MODES = [
    TRACK_MODE_BOTH,
    TRACK_MODE_HEAD,
    TRACK_MODE_EYES,
    ]

DEFAULT_TRACK_MODE = TRACK_MODE_BOTH
DEFAULT_CURSOR_SIZE = 120


def clamp_to_region(pos, region, margin=None):

    x, y = pos
    m = margin or 0
    left, top, w, h = region
    right = left + w
    bot = top + h
    assert m >= 0 and w > 0 and h > 0

    # Clamp pointer position to region
    pos = (
        min(max(x, left), right),
        min(max(y, top), bot))

    # Indicate if clamped position is suitable to use or too far out
    xok = left - m <= x and x <= right + m
    yok = top - m <= y and y <= bot + m
    pos_ok = xok and yok

    return pos, pos_ok


class PredToCursor:

    def __init__(
            self,
            main_window,
            track_mode=DEFAULT_TRACK_MODE,
            eyes_sens=1,
            head_sens=1.8,
            mix_ratio=0.6,
            ):
        self.main_window = main_window
        self.track_mode = track_mode
        self.eyes_sens = eyes_sens
        self.head_sens = head_sens
        self.mix_ratio = mix_ratio
        self.ppcm = get_screen_ppcm()

    @classmethod
    def clamp_to_region(cls, *args, **kwargs):
        return clamp_to_region(*args, **kwargs)

    def _get_relative_pos(self, pos, origin):
        # Convert absolute positions to pixel space relative to widget
        return (
            self.ppcm * pos[0] - origin[0],
            self.ppcm * pos[1] - origin[1])

    def _apply_sensitivity(self, pos, center, sens):
        # Apply sensitivity scaling
        return (
            sens * (pos[0] - center[0]) + center[0],
            sens * (pos[1] - center[1]) + center[1])

    def __call__(self, pred, widget):

        # Get absolute eye and head positions in cm
        if not pred:
            return None
        eyes = pred.get('eyes', None)
        head = pred.get('head', None)

        # Discard data if not needed
        if self.track_mode == TRACK_MODE_EYES:
            head = None
        elif self.track_mode == TRACK_MODE_HEAD:
            eyes = None

        # Get dimensions of widget within monitor setup
        origin = get_abs_origin(self.main_window, widget)
        width = widget.width()
        height = widget.height()
        center = (width / 2, height / 2)

        # Convert to pixels and apply sensitivity scaling (if any)
        if eyes:
            eyes = self._get_relative_pos(eyes, origin)
            eyes = self._apply_sensitivity(eyes, center, self.eyes_sens)
        if head:
            head = self._get_relative_pos(head, origin)
            head = self._apply_sensitivity(head, center, self.head_sens)

        # Combine eye and head if indicated
        if eyes and head:
            r = self.mix_ratio
            pointer = (
                (r * eyes[0] + (1 - r) * head[0]),
                (r * eyes[1] + (1 - r) * head[1]))
        elif eyes:
            pointer = eyes
        elif head:
            pointer = head
        else:
            pointer = None

        return pointer


class Artist(DwellTargetArtist):

    def __init__(self, *args, cursor_size=100, **kwargs):
        super().__init__(*args, **kwargs)
        self.cursor_size = cursor_size

        self.curs_grad = QRadialGradient(0, 0, self.cursor_size)
        self.curs_grad.setColorAt(0.00, QColor.fromHsvF(320/360, 0.6, 0.4, 0.05))  # noqa: E501
        self.curs_grad.setColorAt(0.90, QColor.fromHsvF(320/360, 0.6, 0.4, 0.10))  # noqa: E501
        self.curs_grad.setColorAt(0.95, QColor.fromHsvF(320/360, 0.6, 0.4, 0.15))  # noqa: E501
        self.curs_grad.setColorAt(1.00, QColor.fromHsvF(320/360, 0.6, 0.4, 0.60))  # noqa: E501

    def draw(self, painter, targ_pos, targ_scale, curs_pos=None):
        self.draw_bg_grad(painter, targ_pos)
        self.draw_target(painter, targ_pos, targ_scale)
        if curs_pos is not None:
            self.draw_cursor(painter, curs_pos)

    def draw_demo(self, painter):
        widget = painter.device()
        W, H = widget.width(), widget.height()
        x = (W - 1000) / 2
        inc = 250
        self.draw_bg_grad(painter, (x, H/2))
        self.draw_target(painter, (x, H/2), 1)
        self.draw_target(painter, (x+inc*1, H/2), 0.7)
        self.draw_target(painter, (x+inc*2, H/2), 0.5)
        self.draw_target(painter, (x+inc*3, H/2), 0.2)
        self.draw_target(painter, (x+inc*4, H/2), 0)

        self.draw_cursor(painter, (W/3, H/2))

    def draw_cursor(self, painter, pos):
        painter.save()
        painter.translate(*pos)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.curs_grad)
        painter.drawEllipse(QPointF(0, 0), self.cursor_size, self.cursor_size)
        painter.restore()


class CursorApp(CenteredTextMixin, TargetMixin, BaseModelApp):

    TRACK_MODES = TRACK_MODES
    DEFAULT_TRACK_MODE = DEFAULT_TRACK_MODE
    DEFAULT_CURSOR_SIZE = DEFAULT_CURSOR_SIZE
    DEFAULT_DWELL_TIME = 0.7
    DEFAULT_DWELL_ERR_THRESH = 0.4

    def __init__(
            self,
            *args,
            track_mode=DEFAULT_TRACK_MODE,
            cursor_size=DEFAULT_CURSOR_SIZE,
            dwell_time=DEFAULT_DWELL_TIME,
            dwell_err_thresh=DEFAULT_DWELL_ERR_THRESH,
            # err_thresh=DEFAULT_ERR_THRESH,
            # reset_time=DEFAULT_RESET_TIME,
            # e_alpha=DEFAULT_E_ALPHA,
            # e_beta=DEFAULT_E_BETA,
            save_video=False,
            **kwargs
            ):
        kwargs.setdefault('rows', 3)
        kwargs.setdefault('cols', 3)
        kwargs.setdefault('repeat', 1)
        kwargs.setdefault('randomize', True)
        cam_kwargs = kwargs.setdefault('cam_kwargs', {})
        cam_kwargs['video_out_path'] = (
            os.path.expanduser('~/camera.avi') if save_video else None)

        # Configure inferencing
        kwargs['inf_kwargs'] = dict(
            # smooth_eyes=False,
            # smooth_head=False,
            dwell_kwargs=dict(
                dwell_time=dwell_time,
                # err_thresh=err_thresh,
                # reset_time=reset_time,
                # e_alpha=e_alpha,
                # e_beta=e_beta,
                ),
            )

        super().__init__(*args, **kwargs)

        self.track_mode = track_mode
        self.cursor_size = cursor_size
        self.dwell_time = dwell_time

        self.cursor_pen = QPen(QBrush(Qt.black), 2)

        if self.track_mode not in TRACK_MODES:
            raise RuntimeError('Invalid tracking mode')

        self.pred_to_curs = PredToCursor(
            self.main_window, track_mode=self.track_mode)

        self.target_idx = 0
        self.hover_start_time = None

        self.prev_time = time.perf_counter()

        self.artist = Artist(cursor_size=self.cursor_size)

    def next_target(self):
        self.target_idx = (self.target_idx + 1) % len(self.targets)
        if self.target_idx == 0:
            # Build new targets if new loop
            self.targets = self.build_targets()

    def get_target(self):
        return self.targets[self.target_idx]

    def _test_intersects(self, curs_pos, targ_pos):
        dist = np.sqrt(
            (curs_pos[0] - targ_pos[0]) ** 2 +
            (curs_pos[1] - targ_pos[1]) ** 2)
        return dist <= self.cursor_size

    def render(self, widget, painter):

        # Wait for camera and detector to come online
        if not self.camera_ready:
            self.render_acquiring_camera(widget, painter)
            return

        # return self.artist.draw_demo(painter)

        W, H = widget.width(), widget.height()
        pred = self.get_latest_pred()
        curs_pos = self.pred_to_curs(pred, widget)  # could be None
        curs_ok = curs_pos is not None

        # Clamp cursor to region so that it remains partly visible except
        # when extremely way out of bounds
        if curs_ok:
            margin = max(W, H) / 2
            curs_pos, curs_ok = self.pred_to_curs.clamp_to_region(
                curs_pos, (0, 0, W, H), margin=margin)

        # Get target location
        targ_pos = self.get_target()
        targ_pos = (targ_pos[0] * W, targ_pos[1] * H)

        # Test intersection
        intersects = curs_ok and self._test_intersects(curs_pos, targ_pos)

        # Determine hover time
        hover = 0
        if self.hover_start_time is None:
            if intersects:
                self.hover_start_time = time.perf_counter()
        else:
            # Time spent intersected
            hover = time.perf_counter() - self.hover_start_time
            hover = min(hover, self.dwell_time)

        # Possibly reverse the dwell progress and animation
        if hover and not intersects:
            now = time.perf_counter()
            dt = now - self.prev_time
            hover = max(0, hover - 2*dt)
            if hover <= 0:
                self.hover_start_time = None
            else:
                self.hover_start_time = now - hover

        # Scale to zero as hover approaches target dwell time
        scale = 1 - max(0, min(1, hover / self.dwell_time))

        # Test dwell (requires an intersection)
        dwell = pred['eyes_dwell']
        if dwell and hover > 0:
            act_scale = 1 - max(0, min(1, dwell.act))
            # Harmonic mean of scales
            eps = 1e-8
            scale = 2 / ((1 / (scale+eps)) + (1 / (act_scale+eps))) - eps

        if scale <= 0.001:
            # Move target for next render
            self.next_target()
            self.hover_start_time = None

        # Draw target and cursor
        self.artist.draw(painter, targ_pos, scale, curs_pos=curs_pos)

        # Track previous render time
        self.prev_time = time.perf_counter()
