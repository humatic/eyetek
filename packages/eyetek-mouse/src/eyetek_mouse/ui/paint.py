"""
Drawing shared by the overlay and the menu, and the boxes what they draw
fits in: the windows repaint only what changed.
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPen,
    QRegion,
)

# Around a shape's box: its pen, and antialiasing
MARGIN_PX = 4
BADGE_TOP = 24


def color(hex_color, alpha=1.0):
    c = QColor(hex_color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def draw_cursor(
    painter, center, radius, config, lost=False, dim=False, pressed=False
):
    """The circle, with its crosshair."""
    x, y = center
    opacity = config.opacity
    if pressed:
        opacity = min(1.0, opacity + 0.25)
    if dim:
        opacity *= 0.35
    painter.save()
    if lost:
        pen = QPen(color(config.color, 0.6), 2, Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
    else:
        painter.setPen(QPen(color(config.color, 0.9 if not dim else 0.4), 2))
        painter.setBrush(color(config.color, opacity))
    painter.drawEllipse(QPointF(x, y), radius, radius)
    if config.crosshair and not lost:
        arm = min(8.0, radius / 2)
        painter.setPen(QPen(color(config.color, 1.0 if not dim else 0.5), 2))
        painter.drawLine(QPointF(x - arm, y), QPointF(x + arm, y))
        painter.drawLine(QPointF(x, y - arm), QPointF(x, y + arm))
    painter.restore()


def flash_radius(radius, age):
    return radius * (0.3 + 0.9 * age)


def draw_flash(painter, flash, radius, config):
    """A ring that grows and fades where a click landed."""
    x, y, age = flash
    painter.save()
    painter.setPen(QPen(color(config.color, 1 - age), 3))
    painter.setBrush(Qt.NoBrush)
    r = flash_radius(radius, age)
    painter.drawEllipse(QPointF(x, y), r, r)
    painter.restore()


DWELL_RING_GAP = 6  # between the circle and its dwell ring
DWELL_RING_WIDTH = 4


def draw_dwell(painter, center, radius, progress, config):
    """The ring around the circle that fills as a dwell click nears."""
    r = radius + DWELL_RING_GAP
    rect = QRectF(center[0] - r, center[1] - r, 2 * r, 2 * r)
    painter.save()
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(color(config.color, 0.25), DWELL_RING_WIDTH))
    painter.drawEllipse(rect)
    pen = QPen(color(config.color, 0.95), DWELL_RING_WIDTH)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    # From the top, clockwise (Qt's angles: 1/16 degree, counterclockwise)
    painter.drawArc(rect, 90 * 16, -round(progress * 360 * 16))
    painter.restore()


def dwell_box(center, radius):
    return circle_box(center, radius + DWELL_RING_GAP + DWELL_RING_WIDTH)


def draw_target(painter, target, config):
    """The outline of the control a click went to, fading."""
    x, y, w, h, age = target
    painter.save()
    painter.setPen(QPen(color(config.color, 0.9 * (1 - age)), 2))
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(QRectF(x - 2, y - 2, w + 4, h + 4), 4, 4)
    painter.restore()


def target_box(target):
    x, y, w, h, _ = target
    m = 2 + MARGIN_PX
    return QRectF(x - m, y - m, w + 2 * m, h + 2 * m).toAlignedRect()


def flash_box(flash, radius):
    """The box a flash is drawn in."""
    x, y, age = flash
    return circle_box((x, y), flash_radius(radius, age))


def circle_box(center, radius):
    """The box a circle (e.g. the cursor) is drawn in."""
    r = radius + MARGIN_PX
    return QRectF(center[0] - r, center[1] - r, 2 * r, 2 * r).toAlignedRect()


def badge_font():
    font = QFont()
    font.setPointSize(15)
    font.setWeight(QFont.DemiBold)
    return font


def badge_rect(metrics, width, text, top=BADGE_TOP):
    """Where a badge goes on a window `width` wide (QFontMetrics given)."""
    w = metrics.horizontalAdvance(text) + 40
    h = metrics.height() + 20
    return QRectF((width - w) / 2, top, w, h)


def badge_box(widget, text):
    """The box a badge is drawn in, on `widget`."""
    rect = badge_rect(QFontMetrics(badge_font(), widget), widget.width(), text)
    return rect.adjusted(
        -MARGIN_PX, -MARGIN_PX, MARGIN_PX, MARGIN_PX
    ).toAlignedRect()


def draw_badge(painter, width, text, top=BADGE_TOP):
    """A message in a rounded box, centered at the top."""
    painter.save()
    painter.setFont(badge_font())
    rect = badge_rect(painter.fontMetrics(), width, text, top)
    h = rect.height()
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(20, 20, 28, 220))
    painter.drawRoundedRect(rect, h / 2, h / 2)
    painter.setPen(QColor(255, 255, 255))
    painter.drawText(rect, Qt.AlignCenter, text)
    painter.restore()


def antialiased(widget):
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.Antialiasing)
    return painter


def changed_region(old, new):
    """
    What to repaint going from one scene to the next: scenes are (what,
    box) pairs, each a thing drawn and the box it's drawn in, and every box
    whose thing isn't in both scenes is repainted.
    """
    old_keys = [key for key, _ in old]
    new_keys = [key for key, _ in new]
    region = QRegion()
    for key, box in old:
        if key not in new_keys:
            region = region.united(box)
    for key, box in new:
        if key not in old_keys:
            region = region.united(box)
    return region


def rounded(point, step=0.25):
    """A point to the nearest `step` px: closer moves aren't redrawn."""
    return tuple(round(v / step) * step for v in point)
