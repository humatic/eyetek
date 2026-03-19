import rich  # noqa: F401
import time

from collections import deque
from operator import itemgetter
from PySide6.QtCore import QPointF, QLineF
from PySide6.QtGui import QPen, QBrush, QColor

from eyetek.server.gestures import Gesture

from .base_app import BaseModelApp
from .common import (
    PRIMARY_COLORS, LOCATION_OPTIONS, CenteredTextMixin, GridMixin)
from .cursor_app import TRACK_MODES, DEFAULT_TRACK_MODE, PredToCursor


def get_gesture_label(gest):
    return gest.name.replace('_', ' ').capitalize()


SELECT_MODES_MAP = {get_gesture_label(x): x for x in Gesture}
SELECT_MODES = sorted(SELECT_MODES_MAP.keys())
DEFAULT_SELECT_MODE = get_gesture_label(Gesture.PUCKER)

FIT_MODE_FILL = 'Fill'
FIT_MODE_SQUARE = 'Square'
FIT_MODES = [FIT_MODE_FILL, FIT_MODE_SQUARE]
DEFAULT_FIT_MODE = FIT_MODE_FILL


class IndexDwellTracker:

    def __init__(self, maxlen=100, expiry=0.7, margin=0.05, min_prob=0.4):
        self.expiry = expiry  # in seconds
        self.margin = margin  # in seconds
        self.min_prob = min_prob
        self._deque = deque(maxlen=maxlen)

    def __call__(self, idx):
        assert len(idx) == 2
        self._deque.append((idx, time.perf_counter()))

    def deque_full(self):
        return len(self._deque) == self._deque.maxlen

    def get_recent(self):
        now = time.perf_counter()
        weights = {}
        for idx, t in self._deque:
            td = now - t
            if self.margin <= td and td <= self.expiry:
                # Create normalized weights: deltas closer to margin have
                # higher weights while those closer to expiry are close to zero
                w = self.expiry - td
                # w = 1 - (td - self.margin) / (self.expiry - self.margin)
                weights[idx] = weights.get(idx, 0) + w

        # Find max cumulative weight
        idx, val = max(weights.items(), key=itemgetter(1))

        # Convert to a probability
        val /= sum(weights.values()) + 1e-8

        # Optional: value must exceed threshold
        if self.min_prob and val < self.min_prob:
            return None

        return idx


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


class PositionDwellTracker:

    def __init__(self, alpha=0.01, thresh=0.1, min_count=10, expiry=0.3):
        self.thresh = thresh
        self.min_count = min_count
        self.expiry = expiry  # in seconds
        self._x_ewa = EWA(alpha)
        self._y_ewa = EWA(alpha)
        self._count = 0
        self._prev = None

    def __call__(self, x, y):

        x_avg = self._x_ewa.report(x)
        y_avg = self._y_ewa.report(y)
        d = (x_avg - x)**2 + (y_avg - y)**2
        if d <= self.thresh:
            self._count = min(self._count + 1, self.min_count + 3)
        elif d <= 2*self.thresh:
            self._count = max(self._count - 1, 0)
        else:
            self._count = 0

        if self._count >= self.min_count:
            print(f'{x_avg:0.4f}, {y_avg:0.4f}')
            self._prev = (x_avg, y_avg, time.perf_counter())

    def get_recent(self):
        if self._prev:
            x, y, t = self._prev
            if time.perf_counter() <= t + self.expiry:
                return x, y
        return None


class Checkmark:

    def __init__(self):
        size = 0.35
        pad = ((1 - size) / 2) - 0.5
        p1 = QPointF(pad, pad + 0.7*size)
        p2 = QPointF(pad + 0.3*size, pad + size)
        p3 = QPointF(pad + size, pad)
        self.lines = [QLineF(p1, p2), QLineF(p2, p3)]

    def draw(self, painter, x, y, size):
        painter.save()
        painter.translate(x, y)
        painter.scale(size, size)
        painter.drawLines(self.lines)
        painter.restore()


class GridApp(CenteredTextMixin, GridMixin, BaseModelApp):

    TRACK_MODES = TRACK_MODES
    DEFAULT_TRACK_MODE = DEFAULT_TRACK_MODE
    SELECT_MODES = SELECT_MODES
    DEFAULT_SELECT_MODE = DEFAULT_SELECT_MODE
    LOCATION_OPTIONS = LOCATION_OPTIONS
    FIT_MODES = FIT_MODES
    DEFAULT_FIT_MODE = DEFAULT_FIT_MODE

    def __init__(
            self,
            *args,
            track_mode=DEFAULT_TRACK_MODE,
            select_mode=DEFAULT_SELECT_MODE,
            fit_mode=DEFAULT_FIT_MODE,
            **kwargs
            ):
        kwargs['cam_kwargs'] = dict(face=True, pose=True)
        super().__init__(*args, **kwargs)

        self.track_mode = track_mode
        self.select_mode = select_mode
        self.fit_mode = fit_mode

        if self.track_mode not in TRACK_MODES:
            raise RuntimeError('Invalid tracking mode')
        if self.select_mode not in SELECT_MODES:
            raise RuntimeError('Invalid selection mode')

        self.pred_to_curs = PredToCursor(
            self.main_window, track_mode=self.track_mode)

        # self.track_dwell = PositionDwellTracker(
        #     alpha=0.05, thresh=0.1, min_count=7, expiry=0.3)

        self.track_dwell = IndexDwellTracker()

        self.grid_pen = QPen(QBrush(QColor.fromString('#E6E6E6')), 1)
        self.hover_border = QPen(QBrush(QColor.fromString('#111116')), 1)
        self.hover_fill = QBrush(QColor.fromString('#EFEFF1'))
        self.selected_border = QPen(QBrush(PRIMARY_COLORS[0]), 2)
        self.selected_fill = QBrush(PRIMARY_COLORS[2])
        self.selected_check = QPen(QBrush(PRIMARY_COLORS[0]), 2)
        self.hover_check = QPen(QBrush(QColor.fromString('#111116')), 2)

        # Force absolute pen width regardless of transformations
        self.grid_pen.setCosmetic(True)
        self.hover_border.setCosmetic(True)
        self.selected_border.setCosmetic(True)
        self.selected_check.setCosmetic(True)
        self.hover_check.setCosmetic(True)

        self.check_mark = Checkmark()

        self.selected = set()
        self._last_signal = None

    def try_select(self, gestures):

        # Find first active gesture that matches the selection mode
        select_mode = SELECT_MODES_MAP[self.select_mode]
        signal = next((x for x in gestures if x.type == select_mode), None)

        if signal and signal != self._last_signal:
            # Brand new signal; return true
            self._last_signal = signal
            return True

        # Either no signal or signal already relayed; do nothing
        return False

    def _get_scaling(self, widget):
        w, h = widget.width(), widget.height()
        padx, pady = 0, 0
        if self.fit_mode == FIT_MODE_SQUARE:
            _w = w / self.grid.cols
            _h = h / self.grid.rows
            if _w < _h:
                new = _w * self.grid.rows
                pady = (h - new) / 2
                h = new
            elif _w > _h:
                new = _h * self.grid.cols
                padx = (w - new) / 2
                w = new

        return w, h, padx, pady

    def render(self, widget, painter):

        # Wait for camera and detector to come online
        if not self.camera_ready:
            self.render_acquiring_camera(widget, painter)
            return

        pred = self.get_latest_pred()
        curs_pos = self.pred_to_curs(pred, widget)
        if not curs_pos:
            return
        face_gest = pred.get('face_gest', None) or []
        pose_gest = pred.get('pose_gest', None) or []
        gestures = face_gest + pose_gest
        # if gestures:
        #     print([x.type.name for x in gestures])

        # Calculate best scaling to accommodate grid
        W, H = widget.width(), widget.height()
        sx, sy, padx, pady = self._get_scaling(widget)

        # Clamp cursor to region
        margin = max(W, H) / 2
        curs_pos, curs_ok = self.pred_to_curs.clamp_to_region(
            curs_pos, (padx, pady, W-2*padx, H-2*pady), margin=margin)

        # Adjust cursor location to new scale
        xrel = (curs_pos[0] - padx) / sx
        yrel = (curs_pos[1] - pady) / sy

        if curs_ok:

            # Get grid index where cursor is pointing
            loc_idx = self.get_grid_index(xrel, yrel)

            # Track index dwelling
            self.track_dwell(loc_idx)

            # Test for a gesture selection
            if gestures and self.try_select(gestures):

                # Given that the gesture can throw off the current tracking
                # position, it's better to track recent positions and look
                # for an index that had the most dwell time.
                dwell_idx = self.track_dwell.get_recent()
                if dwell_idx:
                    # Track selection index
                    if dwell_idx in self.selected:
                        self.selected.remove(dwell_idx)
                    else:
                        self.selected.add(dwell_idx)

        # Save drawing settings
        painter.save()

        # Scale screen to unit square
        painter.translate(padx, pady)
        painter.scale(sx, sy)

        # Draw background grid lines
        self.draw_grid_lines(painter, self.grid_pen)

        # Draw selected grid locations
        self.draw_grid_locs(
            painter, self.selected, self.selected_border, self.selected_fill)

        # Draw cursor hover position
        if curs_ok:
            self.draw_grid_locs(
                painter, [loc_idx], self.hover_border, self.hover_fill)

        # Pop drawing settings
        painter.restore()

        # Draw checkmarks
        painter.save()
        for ix, iy in self.selected:
            if curs_ok and loc_idx == (ix, iy):
                painter.setPen(self.hover_check)
            else:
                painter.setPen(self.selected_check)
            x = self.grid.centers_x[ix] * sx + padx
            y = self.grid.centers_y[iy] * sy + pady
            size = min(sx / self.grid.cols, sy / self.grid.rows)
            self.check_mark.draw(painter, x, y, size)
        painter.restore()
