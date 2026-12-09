"""
Controls from the screen's pixels, where the accessibility tree says
nothing (games, remote desktops, apps that draw their own controls): the
compact shapes edges enclose, around the click's anchor.

Edges are where neighboring pixels' brightness differs enough; a few
pixels' gaps between them are closed, so that a word's letters make one
shape, and a button's border another, around its label. Shapes the size of
a control, wholly in the image, are the candidates.
"""

import numpy as np


# Brightness steps (0-255) that make an edge: at least this, or this share
# of the image's range, whichever is more (a faint border on a busy screen
# is no edge)
MIN_CONTRAST = 14
CONTRAST_SHARE = 0.1
GAP_PX = 2  # gaps closed between edges, in the image's pixels


def luminance(rgb):
    """(H, W, 3) uint8 RGB to (H, W) float brightness."""
    rgb = rgb.astype(np.float32)
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def edges(gray):
    """Where brightness steps: a (H, W) bool array."""
    lo, hi = np.percentile(gray, (1, 99))
    threshold = max(MIN_CONTRAST, CONTRAST_SHARE * (hi - lo))
    dx = np.abs(np.diff(gray, axis=1)) >= threshold
    dy = np.abs(np.diff(gray, axis=0)) >= threshold
    out = np.zeros(gray.shape, bool)
    out[:, 1:] |= dx
    out[:, :-1] |= dx
    out[1:, :] |= dy
    out[:-1, :] |= dy
    return out


def dilate(mask, px):
    """Grow a bool mask by `px` pixels (a square)."""
    out = mask.copy()
    for _ in range(px):
        grown = out.copy()
        grown[1:, :] |= out[:-1, :]
        grown[:-1, :] |= out[1:, :]
        grown[:, 1:] |= out[:, :-1]
        grown[:, :-1] |= out[:, 1:]
        out = grown
    return out


def components(mask):
    """
    The bounding boxes (x, y, width, height) of a bool mask's connected
    parts (4-connected), found run by run.
    """
    parent = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    runs = []  # (row, start, end, label)
    previous = []  # the row above's runs: (start, end, label)
    for y, row in enumerate(mask):
        changes = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
        current = []
        for start, end in zip(changes[::2], changes[1::2] - 1):
            label = len(parent)
            parent.append(label)
            for p_start, p_end, p_label in previous:
                if p_start <= end and start <= p_end:  # they touch
                    a, b = find(label), find(p_label)
                    if a != b:
                        parent[max(a, b)] = min(a, b)
            current.append((start, end, label))
            runs.append((y, start, end, label))
        previous = current
    boxes = {}
    for y, start, end, label in runs:
        root = find(label)
        x0, y0, x1, y1 = boxes.get(root, (start, y, end, y))
        boxes[root] = (min(x0, start), min(y0, y), max(x1, end), max(y1, y))
    return [
        (x0, y0, x1 - x0 + 1, y1 - y0 + 1) for x0, y0, x1, y1 in boxes.values()
    ]


def find_shapes(rgb, min_px, max_px, gap_px=GAP_PX):
    """
    The shapes in an (H, W, 3) RGB image that could be controls: between
    `min_px` and `max_px` across (each way), not cut by the image's edge.
    Boxes (x, y, width, height) in the image's pixels.
    """
    gray = luminance(rgb)
    if gray.size == 0:
        return []
    mask = dilate(edges(gray), gap_px)
    height, width = mask.shape
    shapes = []
    for x, y, w, h in components(mask):
        if x == 0 or y == 0 or x + w == width or y + h == height:
            continue  # it goes on past the image: no telling its size
        # The edges, without the gap closing's growth
        x, y, w, h = x + gap_px, y + gap_px, w - 2 * gap_px, h - 2 * gap_px
        if w < min_px or h < min_px or w > max_px or h > max_px:
            continue
        shapes.append((x, y, w, h))
    return shapes
