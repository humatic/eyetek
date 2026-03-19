import os
import rich  # noqa: F401
import time

from enum import Enum
from operator import itemgetter

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import (
    QIcon, QBrush, QColor, QFont, QFontMetrics, QPainterPath, QPixmap)

from eyetek.server.gestures import Gesture
from ..assets import get_asset_path
from .base_app import BaseModelApp
from .common import CenteredTextMixin, GridMixin
from .cursor_app import PredToCursor, TRACK_MODE_BOTH
from .grid_app import (
    get_gesture_label, SELECT_MODES_MAP, SELECT_MODES, IndexDwellTracker)


YELLOW = QColor.fromString('#FBC41C')

DEFAULT_GESTURES = [
    get_gesture_label(Gesture.PUCKER),
    get_gesture_label(Gesture.SHOULDER_UP_LEFT),
    get_gesture_label(Gesture.SHOULDER_UP_RIGHT),
    get_gesture_label(Gesture.BLINK_EITHER),
    get_gesture_label(Gesture.HEAD_TILT_EITHER),
    ]


GESTURE_ICONS = {
    Gesture.BLINK_LEFT: 'gest-blink-left.png',
    Gesture.BLINK_RIGHT: 'gest-blink-right.png',
    Gesture.BLINK_BOTH: 'gest-blink-both.png',
    Gesture.BLINK_EITHER: 'gest-blink-left.png',
    Gesture.BROWS_DOWN: 'gest-brows-down.png',
    Gesture.BROWS_UP: 'gest-brows-up.png',
    Gesture.HEAD_TILT_LEFT: 'gest-head-tilt-left.png',
    Gesture.HEAD_TILT_RIGHT: 'gest-head-tilt-right.png',
    Gesture.HEAD_TILT_EITHER: 'gest-head-tilt-right.png',
    Gesture.PUCKER: 'gest-pucker.png',
    Gesture.SHOULDER_UP_BOTH: 'gest-shoulder-up-both.png',
    Gesture.SHOULDER_UP_LEFT: 'gest-shoulder-up-left.png',
    Gesture.SHOULDER_UP_RIGHT: 'gest-shoulder-up-right.png',
    Gesture.SMILE: 'gest-smile.png',
    Gesture.SMIRK_LEFT: 'gest-smirk-left.png',
    Gesture.SMIRK_RIGHT: 'gest-smirk-right.png',
    }
assert set(Gesture) == set(GESTURE_ICONS.keys())


LETTER_GROUPS = [
    'AEIOU',  # vowels
    'BFMPV',  # soft consonants
    'CSZXQ',  # sibilants
    'DGKTY',  # hard consonants
    'HLNRW',  # nasal consonants
    'J',      # left over
    ]


LETTER_FREQS = [
    ('E', 11.16),
    ('A', 8.49),
    ('R', 7.58),
    ('I', 7.54),
    ('O', 7.16),
    ('T', 6.95),
    ('N', 6.65),
    ('S', 5.73),
    ('L', 5.48),
    ('C', 4.53),
    ('U', 3.63),
    ('D', 3.38),
    ('P', 3.16),
    ('M', 3.01),
    ('H', 3.00),
    ('G', 2.47),
    ('B', 2.07),
    ('F', 1.81),
    ('Y', 1.77),
    ('W', 1.28),
    ('K', 1.10),
    ('V', 1.00),
    ('X', 0.29),
    ('Z', 0.27),
    ('J', 0.19),
    ('Q', 0.19),
    ]


DEFAULT_LETTER_PERM = [4, 1, 0, 2, 3]


def build_letter_groups(perm=None, transpose=True, lower=True):
    # Return 6 groups of 5 letters each (last group has 1)
    # sorted in order of frequency. Each group of letters is internally
    # sorted by frequency.

    perm = DEFAULT_LETTER_PERM if perm is None else perm

    # Sanity checks
    _char_set = set()
    for g in LETTER_GROUPS:
        _char_set |= set(g)
    assert len(_char_set) == 26
    assert set(x[0] for x in LETTER_FREQS)

    char_to_freq = dict(LETTER_FREQS)

    groups = [[(c, char_to_freq[c]) for c in g] for g in LETTER_GROUPS]
    groups = [sorted(g, reverse=True, key=itemgetter(1)) for g in groups]
    groups = [(''.join(c for c, f in g), sum(f for c, f in g)) for g in groups]
    groups = sorted(groups, reverse=True, key=itemgetter(1))
    groups = [x[0] for x in groups]

    if transpose:
        groups = list(''.join(tup) for tup in zip(*groups[:5])) + [groups[5]]
    if perm:
        groups = [''.join([g[i] for i in perm if i < len(g)]) for g in groups]
    if lower:
        groups = [g.lower() for g in groups]

    return groups


def validate_gestures(gestures):
    # if len(gestures) != 5:
    #     raise ValueError('Exactly 5 gestures required')
    if not all(isinstance(g, Gesture) for g in gestures):
        raise TypeError('Invalid gesture types')

    # Force to length 5 if not already
    len_ = 5
    gestures = sorted(gestures, key=lambda x: x.name)[:len_]
    if len(gestures) < len_:
        for g in Gesture:
            if len(gestures) >= len_:
                break
            if g not in gestures:
                gestures.append(g)

    # Sort again
    gestures = sorted(gestures, key=lambda x: x.name)
    assert len(gestures) == len_

    # Smart sort into locations
    T, L, M, R, B = 0, 1, 2, 3, 4
    arr = 5 * [None]
    def insert(i, g):  # noqa: E306
        if arr[i]:
            return False
        if g in arr:
            return False
        # print(f'insert {g.name} at {i}')
        arr[i] = g
        return True

    for g in gestures:
        name = g.name
        if name.endswith('_UP'):
            if insert(T, g):
                continue
        elif name.endswith('_DOWN'):
            if insert(B, g):
                continue
        elif name.endswith('_LEFT'):
            if insert(L, g):
                continue
            if insert(T, g):
                continue
        elif name.endswith('_RIGHT'):
            if insert(R, g):
                continue
            if insert(B, g):
                continue
        insert(M, g)
        insert(B, g)
        insert(T, g)
        insert(R, g)
        insert(L, g)

    return arr


def get_gesture_icon(gesture):
    icon_path = GESTURE_ICONS[gesture]
    return QIcon(get_asset_path(icon_path))


def get_gesture_pixmaps(gesture, size):
    icon = get_gesture_icon(gesture)
    p1 = icon.pixmap(size)
    p2 = replace_pixmap_color(p1, YELLOW)
    return p1, p2


def replace_pixmap_color(pixmap, new_color):
    # Repects alpha channel
    img = pixmap.toImage()
    for y in range(img.height()):
        for x in range(img.width()):
            color = img.pixelColor(x, y)
            alpha = color.alpha()
            color.setRgb(new_color.rgb())
            color.setAlpha(alpha)
            img.setPixelColor(x, y, color)
    return QPixmap.fromImage(img)


class KeyboardAction(Enum):

    TYPE = 1
    SPACE = 2
    BACKSPACE = 3
    ENTER = 4
    SHIFT = 5


KEYBOARD_ACTION_ICONS = {
    KeyboardAction.BACKSPACE: 'keyboard-delete.png',
    KeyboardAction.ENTER: 'keyboard-return.png',
    KeyboardAction.SHIFT: 'keyboard-shift.png',
    KeyboardAction.SPACE: 'keyboard-space.png',
    }


def get_keyboard_action_icon(action):
    icon_path = KEYBOARD_ACTION_ICONS[action]
    return QIcon(get_asset_path(icon_path))


def get_keyboard_action_pixmaps(action, size):
    icon = get_keyboard_action_icon(action)
    p1 = icon.pixmap(size)
    p2 = replace_pixmap_color(p1, YELLOW)
    return p1, p2


def keyboard_action_callback(action, content, context):
    if action == KeyboardAction.TYPE:
        print(f'"{content}" selected')
    else:
        print(f'{action.name} selected')

    text_display = context['text_display']

    if action == KeyboardAction.TYPE:
        text_display.append_text(content)

    elif action == KeyboardAction.SPACE:
        text_display.append_text(' ')

    elif action == KeyboardAction.BACKSPACE:
        text_display.delete_char()

    elif action == KeyboardAction.ENTER:
        text_display.clear_text()

    if action == KeyboardAction.SHIFT:
        context['shift'] = not context['shift']
    else:
        context['shift'] = text_display.is_empty()

    # rich.print(context)


class TextRenderer:

    def __init__(self, font_size=24):
        self.font = QFont()
        self.font.setPointSize(font_size)
        self.font_metrics = QFontMetrics(self.font)

    def __call__(self, painter, text, center):
        painter.save()
        painter.setFont(self.font)
        # painter.drawEllipse(QPointF(0, 0), 10, 10)
        text_center = self.font_metrics.boundingRect(text).center()
        painter.translate(center)
        painter.drawText(-text_center, text)
        painter.restore()


class TextDisplay:

    render_text = TextRenderer(font_size=24)

    def __init__(self, height, pad=24):
        self.height = height
        self.pad = pad

        self.fill_color = QColor.fromString('#050505')
        self.border_color = QColor.fromString('#313335')
        self.text_color = QColor.fromString('#757575')

        self._text = None

    def get_text(self):
        return (
            'Look at a letter and perform its assigned gesture to start typing'
            if self._text is None else self._text)

    def set_text(self, text):
        self._text = text

    def append_text(self, text):
        self._text = (self._text or '') + text

    def clear_text(self):
        self._text = ''

    def delete_char(self):
        if self._text:
            self._text = self._text[:-1]

    def is_empty(self):
        return not self._text

    def render(self, widget, painter):
        w, h = widget.width(), widget.height()
        top = h - self.height

        painter.save()

        painter.fillRect(QRectF(0, top, w, h), self.fill_color)
        painter.setPen(self.border_color)
        painter.drawLine(QPointF(0, top), QPointF(w, top))

        painter.setPen(self.text_color)
        center = QPointF(w / 2, top + self.height / 2 - self.pad)
        self.render_text(painter, self.get_text(), center)

        painter.restore()


class KeyboardButton:

    # Inactive
    DEFAULT_FILL_COLOR = QColor.fromString('#050505')
    DEFAULT_BORDER_COLOR = QColor.fromString('#494C50')
    DEFAULT_TEXT_COLOR = QColor.fromString('#9199A1')

    # Active/ hover
    ACTIVE_FILL_COLOR = QColor.fromString('#252627')
    ACTIVE_BORDER_COLOR = QColor.fromString('#494C50')
    ACTIVE_TEXT_COLOR = QColor.fromString('#FFFFFF')

    render_text = TextRenderer(font_size=24)

    select_effect_dur = 1.2

    def __init__(
            self,
            center,
            radius,
            content=None,
            gesture=None,
            callback=None,
            ):
        assert isinstance(center, QPointF)

        if isinstance(gesture, str):
            # Convert gesture name to enum
            gesture = Gesture[gesture]

        self.center = center
        self.radius = radius
        self.content = content
        self.gesture = gesture
        self.callback = callback

        p_size = 24
        if isinstance(self.content, str):
            self.action = KeyboardAction.TYPE
            self.label = self.content
        else:
            self.action = KeyboardAction(self.content)
            self.label = get_keyboard_action_pixmaps(self.action, p_size)

        if self.gesture is not None:
            self.gest_pixmaps = get_gesture_pixmaps(self.gesture, p_size)
        else:
            self.gest_pixmaps = None

        self._active = False
        self._uppercase = False
        self._selected = 0  # selection time in seconds

    def set_active(self, active):
        self._active = active

    def set_uppercase(self, uppercase):
        self._uppercase = uppercase

    def select(self):
        self._selected = time.perf_counter()
        content = None
        if self.action == KeyboardAction.TYPE:
            content = self.label.upper() if self._uppercase else self.label
        self.callback(self.action, content)

    def is_selected(self):
        return time.perf_counter() - self._selected <= self.select_effect_dur

    def render(self, painter):

        is_selected = self.is_selected()
        if is_selected:
            fill_color = self.ACTIVE_FILL_COLOR
            border_color = self.ACTIVE_BORDER_COLOR
            text_color = YELLOW
        elif self._active:
            fill_color = self.ACTIVE_FILL_COLOR
            border_color = self.ACTIVE_BORDER_COLOR
            text_color = self.ACTIVE_TEXT_COLOR
        else:
            fill_color = self.DEFAULT_FILL_COLOR
            border_color = self.DEFAULT_BORDER_COLOR
            text_color = self.DEFAULT_TEXT_COLOR

        painter.save()

        painter.setPen(border_color)
        painter.setBrush(QBrush(fill_color))
        painter.drawEllipse(self.center, self.radius, self.radius)
        painter.setPen(text_color)

        if self.label:
            if (self._active or is_selected) and self.gest_pixmaps:
                p1, p2 = self.gest_pixmaps
                pixmap = p2 if self.is_selected() else p1
                offset = QPointF(0, 18)
                painter.drawPixmap(
                    self.center - pixmap.rect().center() + offset, pixmap)
                self.render_label(painter, self.center - offset)
            else:
                self.render_label(painter, self.center)

        painter.restore()

    def render_label(self, painter, center):
        if self.label is None:
            pass
        elif isinstance(self.label, str):
            label = self.label.upper() if self._uppercase else self.label
            self.render_text(painter, label, center)
        else:
            # Assumed to be pixmaps
            p1, p2 = self.label
            pixmap = p2 if self.is_selected() else p1
            painter.drawPixmap(center - pixmap.rect().center(), pixmap)


class KeyboardButtonCluster:

    # Inactive
    DEFAULT_FILL_COLOR = QColor.fromString('#313335')
    DEFAULT_BORDER_COLOR = QColor.fromString('#050505')

    # Active/ hover
    ACTIVE_FILL_COLOR = QColor.fromString('#050505')
    ACTIVE_BORDER_COLOR = YELLOW

    # Dimensions
    RADIUS = 64
    PAD = 8
    MARGIN = 24
    OFFSET = 2*RADIUS + PAD
    SIZE = 6*RADIUS + 4*PAD + 2*MARGIN

    def __init__(self, content, gestures=None, action_callback=None):

        if isinstance(content, str):
            # Convert to array
            content = list(content)
        if not isinstance(content, (list, tuple)):
            raise TypeError('String, list, or tuple expected')
        if len(content) != 5:
            raise ValueError('5 content items expected')
        if gestures and len(gestures) != 5:
            raise ValueError('5 gestures expected')

        button_locs = [
            QPointF(0, -self.OFFSET),
            QPointF(-self.OFFSET, 0),
            QPointF(0, 0),
            QPointF(self.OFFSET, 0),
            QPointF(0, self.OFFSET),
            ]
        self.buttons = [
            KeyboardButton(
                loc, self.RADIUS,
                content=c,
                gesture=g,
                callback=action_callback,
                )
            for loc, c, g in zip(button_locs, content, gestures)
            ]

        self._active = False
        self.path = self._build_path()

    def set_active(self, active):
        self._active = active
        for b in self.buttons:
            b.set_active(active)

    def set_uppercase(self, uppercase):
        for b in self.buttons:
            b.set_uppercase(uppercase)

    def select(self, gesture):
        b = next((b for b in self.buttons if b.gesture == gesture), None)
        if b:
            b.select()

    def _build_path(self):

        o = self.OFFSET
        r = self.RADIUS
        r2 = 2*r
        rp = self.RADIUS + self.PAD
        rp2 = 2*rp

        rects = [
            QRectF(0, 0, rp2, rp2),
            QRectF(0, 0, r2, r2),
            QRectF(0, 0, rp2, rp2),
            QRectF(0, 0, r2, r2),
            QRectF(0, 0, rp2, rp2),
            QRectF(0, 0, r2, r2),
            QRectF(0, 0, rp2, rp2),
            QRectF(0, 0, r2, r2),
            ]

        rects[0].moveCenter(QPointF(o, 0))
        rects[1].moveCenter(QPointF(o, -o))
        rects[2].moveCenter(QPointF(0, -o))
        rects[3].moveCenter(QPointF(-o, -o))
        rects[4].moveCenter(QPointF(-o, 0))
        rects[5].moveCenter(QPointF(-o, o))
        rects[6].moveCenter(QPointF(0, o))
        rects[7].moveCenter(QPointF(o, o))

        p = QPointF(rects[0].center().x(), rects[0].bottom())
        path = QPainterPath(p)
        path.arcTo(rects[0], -90, 180)
        path.arcTo(rects[1], -90, -90)
        path.arcTo(rects[2], 0, 180)
        path.arcTo(rects[3], 0, -90)
        path.arcTo(rects[4], 90, 180)
        path.arcTo(rects[5], 90, -90)
        path.arcTo(rects[6], 180, 180)
        path.arcTo(rects[7], 180, -90)
        path.closeSubpath()

        return path

    def render(self, painter):

        if self._active:
            fill_color = self.ACTIVE_FILL_COLOR
            border_color = self.ACTIVE_BORDER_COLOR
        else:
            fill_color = self.DEFAULT_FILL_COLOR
            border_color = self.DEFAULT_BORDER_COLOR

        painter.save()

        painter.setPen(border_color)
        painter.setBrush(QBrush(fill_color))
        painter.drawPath(self.path)

        for b in self.buttons:
            b.render(painter)

        painter.restore()


class KeyboardApp(CenteredTextMixin, GridMixin, BaseModelApp):

    GESTURES = SELECT_MODES
    DEFAULT_GESTURES = DEFAULT_GESTURES
    GESTURE_LABEL_MAP = SELECT_MODES_MAP

    def __init__(
            self,
            *args,
            gestures=DEFAULT_GESTURES,
            save_video=False,
            **kwargs
            ):
        kwargs.update(
            rows=2,
            cols=3,
            cam_kwargs=dict(
                face=True,
                pose=True,
                video_out_path=(
                    os.path.expanduser('~/camera.avi')
                    if save_video else None),
                ),
            )
        super().__init__(*args, **kwargs)
        self.gestures = validate_gestures(gestures)
        self.track_mode = TRACK_MODE_BOTH

        self.pred_to_curs = PredToCursor(
            self.main_window, track_mode=self.track_mode)

        self.track_dwell = IndexDwellTracker()

        self._start_time = None

        self._last_signal = None

        self.bkgd_color = QColor.fromString('#19191A')
        self.text_display = TextDisplay(160)

        self.context = dict(
            text_display=self.text_display,
            shift=True,
            )

        def action_callback(*args):
            return keyboard_action_callback(*args, self.context)

        cluster_kwargs = dict(
            gestures=self.gestures,
            action_callback=action_callback,
            )

        letter_groups = build_letter_groups()
        self.clusters = [
            KeyboardButtonCluster(letter_groups[4], **cluster_kwargs),
            KeyboardButtonCluster(letter_groups[3], **cluster_kwargs),
            KeyboardButtonCluster([
                letter_groups[5],
                KeyboardAction.SHIFT,
                KeyboardAction.SPACE,
                KeyboardAction.ENTER,
                KeyboardAction.BACKSPACE,
                ], **cluster_kwargs),
            KeyboardButtonCluster(letter_groups[1], **cluster_kwargs),
            KeyboardButtonCluster(letter_groups[0], **cluster_kwargs),
            KeyboardButtonCluster(letter_groups[2], **cluster_kwargs),
            ]

        self.cluster_map = {}
        k = 0
        for iy, y in enumerate(self.grid.centers_y):
            for ix, x in enumerate(self.grid.centers_x):
                self.cluster_map[(ix, iy)] = self.clusters[k]
                k += 1

    def try_select(self, gestures):

        # Find first active gesture that matches one of the selection modes
        # select_mode = SELECT_MODES_MAP[self.select_mode]
        signal = next((x for x in gestures if x.type in self.gestures), None)

        if signal and signal != self._last_signal:
            # Brand new signal; return true
            self._last_signal = signal
            return signal.type

        # Either no signal or signal already relayed; do nothing
        return None

    def render(self, widget, painter):

        # Dark background
        painter.fillRect(widget.rect(), self.bkgd_color)

        # Wait for camera and detector to come online
        if not self.camera_ready:
            self.render_acquiring_camera(widget, painter, color='white')
            return

        # Get latest cursor and gesture predictions
        pred = self.get_latest_pred()
        curs_pos = self.pred_to_curs(pred, widget)
        if not curs_pos:
            return
        face_gest = pred.get('face_gest', None) or []
        pose_gest = pred.get('pose_gest', None) or []
        gestures = face_gest + pose_gest

        # Track start time
        if not self._start_time:
            self._start_time = time.perf_counter()

        # Disallow gesture selections initially for short time
        if time.perf_counter() - self._start_time < 0.8:
            gestures = []

        # Dims of main activity area
        W, H = widget.width(), widget.height()
        H -= self.text_display.height

        # Clamp cursor to region
        margin = max(W, H) / 2
        curs_pos, curs_ok = self.pred_to_curs.clamp_to_region(
            curs_pos, (0, 0, W, H), margin=margin)

        # Text area
        self.text_display.render(widget, painter)

        # Adjust cursor location relative to activity area
        xrel = curs_pos[0] / W
        yrel = curs_pos[1] / H

        curs_idx = None
        dwell_idx = None
        active_gest = None
        if curs_ok:

            # Get grid index where cursor is pointing
            curs_idx = self.get_grid_index(xrel, yrel)

            # Track index dwelling
            self.track_dwell(curs_idx)

            # Test for a gesture selection
            active_gest = self.try_select(gestures) if gestures else None
            if active_gest:

                # Given that the gesture can throw off the current tracking
                # position, it's better to track recent positions and look
                # for an index that had the most dwell time.
                dwell_idx = self.track_dwell.get_recent()

        # Update state and make selection as indicated
        active_idx = dwell_idx or curs_idx
        for idx, clus in self.cluster_map.items():
            clus.set_active(active_idx == idx)
            clus.set_uppercase(self.context['shift'])
            if active_gest and dwell_idx and dwell_idx == idx:
                clus.select(active_gest)

        scale = min(W / self.grid.cols, H / self.grid.rows)
        scale /= KeyboardButtonCluster.SIZE

        for idx, clus in self.cluster_map.items():
            ix, iy = idx
            x = self.grid.centers_x[ix]
            y = self.grid.centers_y[iy]
            painter.save()
            painter.scale(scale, scale)
            painter.translate(x*W/scale, y*H/scale)
            clus.render(painter)
            painter.restore()


if __name__ == '__main__':
    groups = build_letter_groups()
    rich.print(groups)
