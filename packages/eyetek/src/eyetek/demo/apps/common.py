import numpy as np
import time

from PySide6.QtCore import Qt, QPointF, QLineF, QRectF
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QFontMetrics,
    QPainterPath,
    QPen,
    QRadialGradient,
    )


PRIMARY_COLORS = [
    QColor(205, 51, 230, 255),  # full opaque
    QColor(205, 51, 230, 153),  # 60% opaque
    QColor(205, 51, 230, 51),  # 20% opaque
    QColor(205, 51, 230, 25),  # 10% opaque
    QColor(205, 51, 230, 10),  # 4% opaque
    ]


LOCATION_OPTIONS = [
    (2, 2),
    (3, 2),
    (3, 3),
    (4, 3),
    (4, 4),
    (5, 4),
    (5, 5),
    (6, 5),
    (6, 6),
    (8, 5),
    (8, 6),
    ]


def build_targets(rows, cols, repeat=1, randomize=True, flatten=False):

    X, dx = np.linspace(0, 1, cols + 1, retstep=True)
    Y, dy = np.linspace(0, 1, rows + 1, retstep=True)

    if randomize:
        locs = np.random.uniform(0, 1, size=(rows, cols, 2, repeat))
        for i in range(cols):
            locs[:, i, 0] = locs[:, i, 0] * dx + X[i]
        for i in range(rows):
            locs[i, :, 1] = locs[i, :, 1] * dy + Y[i]
    else:
        locs = np.zeros((rows, cols, 2, repeat))
        for i in range(cols):
            locs[:, i, 0] = X[i] + dx / 2
        for i in range(rows):
            locs[i, :, 1] = Y[i] + dy / 2

    if flatten:
        locs = locs.transpose(3, 0, 1, 2).reshape(-1, 2)
        if randomize:
            np.random.shuffle(locs)
        else:
            # Kind of a hack: force rows locations out to edges of screen
            if cols < 5:
                ratio = (1 - dx/3) / (1 - dx)
                locs[:, 0] = ratio * (locs[:, 0] - 0.5) + 0.5
            if rows < 5:
                ratio = (1 - dy/2) / (1 - dy)
                locs[:, 1] = ratio * (locs[:, 1] - 0.5) + 0.5

    return locs


class TargetMixin:

    def __init__(
            self,
            *args,
            rows=3,
            cols=3,
            repeat=1,
            randomize=True,
            **kwargs
            ):
        super().__init__(*args, **kwargs)

        self.target_rows = rows
        self.target_cols = cols
        self.target_repeat = repeat
        self.target_randomize = randomize
        self.targets = self.build_targets()

        self.target_border_pen = QPen(QBrush(PRIMARY_COLORS[0]), 2)
        self.target_hover_brush = QBrush(PRIMARY_COLORS[1])
        self.target_fill_brush = QBrush(PRIMARY_COLORS[2])

    def build_targets(self):
        return build_targets(
            self.target_rows,
            self.target_cols,
            repeat=self.target_repeat,
            randomize=self.target_randomize,
            flatten=True,
            )

    def draw_target(self, painter, pos, size, hover=False):
        painter.save()
        painter.setPen(self.target_border_pen)
        painter.setBrush(
            self.target_hover_brush if hover else self.target_fill_brush)
        painter.drawEllipse(QPointF(*pos), size, size)
        painter.restore()


class Grid:

    def __init__(self, rows, cols, square=False):
        self.rows = rows
        self.cols = cols
        self.edges_x, self.dx = np.linspace(0, 1, cols + 1, retstep=True)
        self.edges_y, self.dy = np.linspace(0, 1, rows + 1, retstep=True)
        self.centers_x = self.edges_x[:-1] + self.dx / 2
        self.centers_y = self.edges_y[:-1] + self.dy / 2


class GridMixin:

    def __init__(
            self,
            *args,
            rows=3,
            cols=3,
            square=True,
            **kwargs
            ):
        super().__init__(*args, **kwargs)
        self.grid = Grid(rows, cols, square=square)

        self.lines_x = [QLineF(x, 0, x, 1) for x in self.grid.edges_x]
        self.lines_y = [QLineF(0, y, 1, y) for y in self.grid.edges_y]

    def get_grid_index(self, xrel, yrel):
        i = min(int(max(xrel, 0) / self.grid.dx), self.grid.cols-1)
        j = min(int(max(yrel, 0) / self.grid.dy), self.grid.rows-1)
        return i, j

    def draw_grid_lines(self, painter, pen):
        painter.save()
        painter.setPen(pen)
        painter.drawLines(self.lines_x + self.lines_y)
        painter.restore()

    def draw_grid_locs(self, painter, indices, border_pen, fill_brush):
        dx = self.grid.dx
        dy = self.grid.dy
        painter.save()
        painter.setPen(border_pen)
        painter.setBrush(fill_brush)
        rects = []
        for ix, iy in indices:
            x = self.grid.edges_x[ix]
            y = self.grid.edges_y[iy]
            rects.append(QRectF(x, y, dx, dy))
        painter.drawRects(rects)
        painter.restore()


class CenteredTextArtist:

    def __init__(self, size=24, bold=False):

        self.font = QFont()
        self.font.setPointSize(size)
        self.font.setBold(bold)
        self.metrics = QFontMetrics(self.font)

    def draw_text(self, painter, text, pos=None, color=None):

        pos = (0, 0) if pos is None else pos
        painter.save()
        painter.setFont(self.font)
        if color:
            painter.setPen(color)
        # painter.drawEllipse(QPointF(0, 0), 10, 10)
        text_center = self.metrics.boundingRect(text).center()
        painter.translate(*pos)
        painter.drawText(-text_center.x(), -text_center.y(), text)
        painter.restore()


class CenteredTextMixin:

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ct_default_text_artist = CenteredTextArtist(size=24, bold=False)
        self.ct_large_text_artist = CenteredTextArtist(size=48, bold=True)

    def render_centered_text(
            self, widget, painter, text, large=False, color=None):

        pos = (widget.width() / 2, widget.height() / 2)
        artist = self.ct_large_text_artist if large else self.ct_default_text_artist  # noqa: E501
        artist.draw_text(painter, text, pos=pos, color=color)

    def render_acquiring_camera(self, widget, painter, **kwargs):
        text = 'Acquiring camera…'
        self.render_centered_text(widget, painter, text, **kwargs)


class DwellTargetArtist:

    def __init__(self):

        # General sizes
        self.outer_r = 90
        self.inner_r = 25
        self.center_r = 5
        self.center_width = 3

        # Array of primary color with varying saturation
        self.primary = [
            QColor.fromHsvF(0.82, i*0.1, 1)
            for i in range(11)
            ]
        self.center_color = self.primary[9]
        # self.center_color = QColor.fromHsvF(320/360, .2, 0.13)

        # Background gradient color
        self.bg_grad_color = QColor.fromHsvF(0.82, 0.1, 0.9)

        # Fill gradient
        light = self.primary[2]  # or 2
        dark = self.primary[4]
        grad_points = np.linspace(0, 1, 7)
        grad_colors = [light, dark, light, dark, light, dark, light]
        self._fill_grad = QConicalGradient(0, 0, 0)
        for p, c in zip(grad_points, grad_colors):
            self._fill_grad.setColorAt(p, c)

        # Animation timer frequencies
        self.pulse_freq = 0.2
        self.spin_freq = 0.2

    def _get_pulse(self):
        t = (time.perf_counter() * self.pulse_freq) % 1
        t *= 2*np.pi
        pulse = (1 + np.cos(2*t) - np.cos(t)) / 3
        pulse = np.clip(pulse, 0, 1)
        return pulse

    def _get_spin(self):
        t = (time.perf_counter() * self.spin_freq) % 1
        return 360 * t

    def draw_halo(self, painter, pos, scale):

        # Full size is scale=1; smallest size is scale=0
        assert 0 <= scale <= 1

        # Pulse animation timer that dampens as scale decreases
        pulse = scale * self._get_pulse()

        painter.save()
        painter.setPen(Qt.NoPen)
        painter.translate(*pos)

        size = self.inner_r + scale * (self.outer_r - self.inner_r)
        outer = size + 4*(pulse - 1)
        inner = size - 4*pulse - (6 + 12*scale)

        path = QPainterPath()
        path.addEllipse(QPointF(0, 0), outer, outer)
        path.addEllipse(QPointF(0, 0), inner, inner)

        self._fill_grad.setAngle(self._get_spin())
        painter.setBrush(self._fill_grad)
        painter.drawPath(path)

        painter.save()
        painter.setOpacity(max(0, 1-5*scale))
        painter.setBrush(QBrush(self.primary[5]))
        painter.drawPath(path)
        painter.restore()

        painter.restore()

    def draw_center(self, painter, pos):
        painter.save()
        painter.translate(*pos)
        painter.rotate(45)
        r = self.center_r
        p1 = r * QPointF(-1, 0)
        p2 = r * QPointF(1, 0)
        p3 = r * QPointF(0, -1)
        p4 = r * QPointF(0, 1)
        pen = QPen(QBrush(self.center_color), self.center_width, c=Qt.RoundCap)
        painter.setPen(pen)
        painter.drawLines([QLineF(p1, p2), QLineF(p3, p4)])
        painter.restore()

    def draw_bg_grad(self, painter, pos):

        # Background gradient
        painter.save()
        widget = painter.device()
        bg_r = 1.2 * max(widget.width(), widget.height())
        grad = QRadialGradient(pos[0], pos[1], bg_r)
        grad.setColorAt(0, Qt.white)
        grad.setColorAt(1, self.bg_grad_color)
        painter.fillRect(widget.rect(), grad)
        painter.restore()

    def draw_target(self, painter, pos, scale):
        self.draw_halo(painter, pos, scale)
        self.draw_center(painter, pos)

    def draw(self, painter, pos, scale):
        self.draw_bg_grad(painter, pos)
        self.draw_target(painter, pos, scale)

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
