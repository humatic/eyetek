"""
Measuring a camera's angles of view with a chessboard.

The camera sees a chessboard from many angles and distances; OpenCV fits
the camera's focal lengths to where its corners appear, and the angles of
view follow from those and the frame size. The squares' size doesn't
matter for the angles, so any printed or displayed chessboard of the right
pattern works.
"""

import math

import cv2
import numpy as np


# Inner corners of the pattern: a board of 10 by 7 squares
PATTERN = (9, 6)

# Views needed for a stable fit, and how different each must be from the
# views kept so far (see _signature)
VIEWS_NEEDED = 15
MIN_CHANGE = 0.08

# Fit only the focal lengths, principal point and radial distortion: the
# few views a person holds up don't pin down more
CALIBRATE_FLAGS = cv2.CALIB_FIX_K3 | cv2.CALIB_ZERO_TANGENT_DIST

_FIND_FLAGS = (
    cv2.CALIB_CB_ADAPTIVE_THRESH
    | cv2.CALIB_CB_NORMALIZE_IMAGE
    | cv2.CALIB_CB_FAST_CHECK
)
_SUBPIX_CRITERIA = (
    cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER,
    30,
    0.001,
)

# The pattern's corners in its own plane, one unit per square
_OBJECT_POINTS = np.zeros((PATTERN[0] * PATTERN[1], 3), np.float32)
_OBJECT_POINTS[:, :2] = np.mgrid[0 : PATTERN[0], 0 : PATTERN[1]].T.reshape(
    -1, 2
)


def find_corners(frame):
    """The pattern's inner corners in a BGR frame (refined), or None."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    found, corners = cv2.findChessboardCorners(gray, PATTERN, _FIND_FLAGS)
    if not found:
        return None
    return cv2.cornerSubPix(
        gray, corners, (11, 11), (-1, -1), _SUBPIX_CRITERIA
    )


def _signature(corners, width, height):
    """
    Where the board is, how big, and how tilted, roughly scale-free: views
    whose signatures are close add little to the fit.
    """
    points = corners.reshape(-1, 2) / (width, height)
    cols, rows = PATTERN
    quad = points[[0, cols - 1, cols * rows - 1, cols * (rows - 1)]]
    top, right, bottom, left = (
        np.linalg.norm(quad[i] - quad[(i + 1) % 4]) for i in range(4)
    )
    size = math.sqrt(cv2.contourArea(quad.astype(np.float32)))
    return np.array(
        [
            *points.mean(axis=0),
            size,
            (top - bottom) / max(top + bottom, 1e-9),
            (left - right) / max(left + right, 1e-9),
        ]
    )


class FovMeasurement:
    """Collects views of the chessboard, then fits the angles of view."""

    def __init__(self, views_needed=VIEWS_NEEDED, min_change=MIN_CHANGE):
        self.views_needed = views_needed
        self.min_change = min_change
        self.resolution = None  # (width, height) of the frames
        self._corners = []
        self._signatures = []

    @property
    def views(self):
        return len(self._corners)

    @property
    def done(self):
        return self.views >= self.views_needed

    def add(self, frame):
        """
        Look for the board in a frame. Returns whether it was found; a new
        enough view of it is kept.
        """
        height, width = frame.shape[:2]
        if self.resolution not in (None, (width, height)):
            raise ValueError("The frame size changed while measuring")
        self.resolution = (width, height)
        corners = find_corners(frame)
        if corners is None:
            return False
        signature = _signature(corners, width, height)
        if all(
            np.linalg.norm(signature - s) >= self.min_change
            for s in self._signatures
        ):
            self._corners.append(corners)
            self._signatures.append(signature)
        return True

    def result(self):
        """
        The angles of view, as {resolution, degrees: (horizontal,
        vertical)}, and the fit's error (RMS, in pixels).
        """
        if not self._corners:
            raise ValueError("No views of the chessboard")
        width, height = self.resolution
        error, matrix, *_ = cv2.calibrateCamera(
            [_OBJECT_POINTS] * self.views,
            self._corners,
            (width, height),
            None,
            None,
            flags=CALIBRATE_FLAGS,
        )
        fx, fy = matrix[0, 0], matrix[1, 1]
        degrees = (
            round(math.degrees(2 * math.atan(width / (2 * fx))), 1),
            round(math.degrees(2 * math.atan(height / (2 * fy))), 1),
        )
        return dict(resolution=(width, height), degrees=degrees), float(error)
