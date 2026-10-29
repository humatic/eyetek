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
VIEWS_NEEDED = 25
MIN_CHANGE = 0.08

# A view counts only when the board is found twice in a row this close to
# where it was (the largest corner movement, as a share of the frame's
# width): a board moving in the hand blurs, and its corners are off
STEADY = 0.004

# After a first fit, views fitting much worse than the median view (and
# worse than this many pixels, RMS) are dropped, and the fit is repeated.
# Some views are always kept.
OUTLIER_FACTOR = 2.5
OUTLIER_MIN_PX = 0.5
MAX_DROPPED = 0.3

# Fit the focal length (with square pixels), the principal point and radial
# distortion only: the views a person holds up don't pin down more
CALIBRATE_FLAGS = (
    cv2.CALIB_FIX_K3 | cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_ASPECT_RATIO
)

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
        self._previous = None  # corners found in the last frame

    @property
    def views(self):
        return len(self._corners)

    @property
    def done(self):
        return self.views >= self.views_needed

    def add(self, frame):
        """
        Look for the board in a frame: "missing", "moving" (found, but not
        where it was in the last frame), or "steady". A steady view that's
        new enough is kept.
        """
        height, width = frame.shape[:2]
        if self.resolution not in (None, (width, height)):
            raise ValueError("The frame size changed while measuring")
        self.resolution = (width, height)
        corners = find_corners(frame)
        previous, self._previous = self._previous, corners
        if corners is None:
            return "missing"
        moved = (
            np.inf
            if previous is None
            else np.abs(corners - previous).max() / width
        )
        if moved > STEADY:
            return "moving"
        signature = _signature(corners, width, height)
        if all(
            np.linalg.norm(signature - s) >= self.min_change
            for s in self._signatures
        ):
            self._corners.append(corners)
            self._signatures.append(signature)
        return "steady"

    def _fit(self, views):
        """A fit to these views: (RMS error, camera matrix, RMS per view)."""
        objects = [_OBJECT_POINTS] * len(views)
        error, matrix, distortion, rvecs, tvecs = cv2.calibrateCamera(
            objects,
            views,
            self.resolution,
            np.eye(3),  # only its aspect ratio (1) is used
            None,
            flags=CALIBRATE_FLAGS,
        )
        per_view = []
        for corners, rvec, tvec in zip(views, rvecs, tvecs):
            projected, _ = cv2.projectPoints(
                _OBJECT_POINTS, rvec, tvec, matrix, distortion
            )
            residuals = projected.reshape(-1, 2) - corners.reshape(-1, 2)
            per_view.append(math.sqrt((residuals**2).sum(axis=1).mean()))
        return float(error), matrix, np.array(per_view)

    def result(self):
        """
        The angles of view, as {resolution, degrees: (horizontal,
        vertical)}; the fit's error (RMS, in pixels); and how many views it
        used, after dropping outliers.
        """
        if not self._corners:
            raise ValueError("No views of the chessboard")
        views = list(self._corners)
        error, matrix, per_view = self._fit(views)
        limit = max(OUTLIER_FACTOR * np.median(per_view), OUTLIER_MIN_PX)
        worst_first = np.argsort(per_view)[::-1]
        drop = [i for i in worst_first if per_view[i] > limit]
        drop = drop[: int(MAX_DROPPED * len(views))]
        if drop:
            views = [v for i, v in enumerate(views) if i not in drop]
            error, matrix, _ = self._fit(views)

        width, height = self.resolution
        fx, fy = matrix[0, 0], matrix[1, 1]
        degrees = (
            round(math.degrees(2 * math.atan(width / (2 * fx))), 1),
            round(math.degrees(2 * math.atan(height / (2 * fy))), 1),
        )
        fov = dict(resolution=(width, height), degrees=degrees)
        return fov, error, len(views)
