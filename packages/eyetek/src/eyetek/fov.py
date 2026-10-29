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

# A view counts only when the board is found this close to where it was
# the last time (the largest corner movement, as a share of the frame's
# width), with at most one frame without it in between: a board swung
# around blurs, and its corners are off. A hand's tremor is fine.
STEADY = 0.02

# A trimmed fit: after each fit, corners much farther off than is typical
# (OUTLIER_FACTOR robust standard deviations, from the median error, and at
# least OUTLIER_MIN_PX) are left out, and the fit is repeated, up to
# TRIM_ROUNDS times. The first round compares each view's corners with
# that view's own (a few bad corners skew its whole pose); later ones, with
# all corners. A view with too few corners left is left out whole.
OUTLIER_FACTOR = 3
OUTLIER_MIN_PX = 0.5
TRIM_ROUNDS = 3
MIN_VIEW_CORNERS = PATTERN[0] * PATTERN[1] // 2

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


def _outlier_limit(errors):
    """Errors above this are outliers: see OUTLIER_FACTOR."""
    median = np.median(errors)
    spread = 1.4826 * np.median(np.abs(errors - median))  # robust std
    return max(median + OUTLIER_FACTOR * spread, OUTLIER_MIN_PX)


class FovMeasurement:
    """Collects views of the chessboard, then fits the angles of view."""

    def __init__(self, views_needed=VIEWS_NEEDED, min_change=MIN_CHANGE):
        self.views_needed = views_needed
        self.min_change = min_change
        self.resolution = None  # (width, height) of the frames
        self._corners = []
        self._signatures = []
        self._previous = None  # corners found the last time
        self._missed = 0  # frames without the board since

    @property
    def views(self):
        return len(self._corners)

    @property
    def done(self):
        return self.views >= self.views_needed

    def add(self, frame):
        """
        Look for the board in a frame: "missing", "moving" (found, but not
        near where it was the last time), or "steady". A steady view that's
        new enough is kept.
        """
        height, width = frame.shape[:2]
        if self.resolution not in (None, (width, height)):
            raise ValueError("The frame size changed while measuring")
        self.resolution = (width, height)
        corners = find_corners(frame)
        if corners is None:
            self._missed += 1
            if self._missed > 1:
                self._previous = None
            return "missing"
        previous, self._previous, self._missed = self._previous, corners, 0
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

    def _fit(self, corners, masks):
        """
        A fit to the corners the masks keep, from the views that keep enough
        of them: the camera matrix, those views' indexes, and each of their
        corners' errors (pixels; all of them, kept or not).
        """
        used = [i for i, m in enumerate(masks) if m.sum() >= MIN_VIEW_CORNERS]
        if not used:
            raise ValueError("Too few corners fit")
        _, matrix, distortion, rvecs, tvecs = cv2.calibrateCamera(
            [_OBJECT_POINTS[masks[i]] for i in used],
            [corners[i][masks[i]] for i in used],
            self.resolution,
            np.eye(3),  # only its aspect ratio (1) is used
            None,
            flags=CALIBRATE_FLAGS,
        )
        errors = []
        for i, rvec, tvec in zip(used, rvecs, tvecs):
            projected, _ = cv2.projectPoints(
                _OBJECT_POINTS, rvec, tvec, matrix, distortion
            )
            residuals = projected.reshape(-1, 2) - corners[i].reshape(-1, 2)
            errors.append(np.linalg.norm(residuals, axis=1))
        return matrix, used, errors

    def result(self):
        """
        The angles of view, as {resolution, degrees: (horizontal,
        vertical)}; the fit's error (RMS over the corners used, in pixels);
        and how many views it used. Corners far off the fit are left out
        (see OUTLIER_FACTOR); every corner is checked again against each
        new fit, so that ones left out early can come back.
        """
        if not self._corners:
            raise ValueError("No views of the chessboard")
        corners = [c.reshape(-1, 1, 2) for c in self._corners]
        masks = [np.ones(len(c), bool) for c in corners]
        for round_ in range(TRIM_ROUNDS + 1):
            matrix, used, errors = self._fit(corners, masks)
            kept = np.concatenate([e[masks[i]] for i, e in zip(used, errors)])
            limit = _outlier_limit(kept)
            new_masks = list(masks)
            for i, e in zip(used, errors):
                view_limit = _outlier_limit(e) if round_ == 0 else 0
                new_masks[i] = e <= max(limit, view_limit)
            if all((a == b).all() for a, b in zip(masks, new_masks)):
                break
            masks = new_masks
        error = float(np.sqrt(np.mean(kept**2)))

        width, height = self.resolution
        fx, fy = matrix[0, 0], matrix[1, 1]
        degrees = (
            round(math.degrees(2 * math.atan(width / (2 * fx))), 1),
            round(math.degrees(2 * math.atan(height / (2 * fy))), 1),
        )
        fov = dict(resolution=(width, height), degrees=degrees)
        return fov, error, len(used)
