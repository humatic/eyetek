import functools
import math

import cv2
import numpy as np
import pytest

from fastapi.testclient import TestClient

from eyetek.api import sessions
from eyetek.api.app import create_app
from eyetek.fov import PATTERN, FovMeasurement


WIDTH, HEIGHT = 640, 480
SQUARE = 40  # pixels per square in the board image
MARGIN = SQUARE


def _board():
    cols, rows = PATTERN[0] + 1, PATTERN[1] + 1
    image = np.full(
        (rows * SQUARE + 2 * MARGIN, cols * SQUARE + 2 * MARGIN), 255, np.uint8
    )
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                y, x = MARGIN + r * SQUARE, MARGIN + c * SQUARE
                image[y : y + SQUARE, x : x + SQUARE] = 0
    return image


def _view(board, matrix, rvec, tvec):
    """The board as a camera with this matrix sees it from this pose."""
    h, w = board.shape
    # Board image corners, in the pattern's units (one per square, with the
    # first inner corner at the origin)
    image_pts = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    object_pts = np.hstack(
        [(image_pts - MARGIN) / SQUARE - 1, np.zeros((4, 1))]
    ).astype(np.float32)
    projected, _ = cv2.projectPoints(object_pts, rvec, tvec, matrix, None)
    homography = cv2.getPerspectiveTransform(
        image_pts, projected.reshape(-1, 2).astype(np.float32)
    )
    gray = cv2.warpPerspective(
        board, homography, (WIDTH, HEIGHT), borderValue=200
    )
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def _camera_matrix(degrees):
    """A camera with these horizontal and vertical angles of view."""
    fx = WIDTH / 2 / math.tan(math.radians(degrees[0]) / 2)
    fy = HEIGHT / 2 / math.tan(math.radians(degrees[1]) / 2)
    return np.array([[fx, 0, WIDTH / 2], [0, fy, HEIGHT / 2], [0, 0, 1]])


def _views(matrix, count, seed=0):
    """The board from random poses, as a person might hold it up."""
    board = _board()
    rng = np.random.default_rng(seed)
    for _ in range(count):
        rvec = rng.uniform(-0.5, 0.5, 3) * [1, 1, 0.3]
        tvec = np.array([*rng.uniform(-3, -1, 2), rng.uniform(12, 25)])
        yield _view(board, matrix, rvec, tvec)


def test_measures_a_known_camera():
    measurement = FovMeasurement(views_needed=10)
    for frame in _views(_camera_matrix((54, 42)), 200):
        measurement.add(frame)
        if measurement.done:
            break
    assert measurement.done

    fov, error = measurement.result()
    assert fov["resolution"] == (WIDTH, HEIGHT)
    assert fov["degrees"] == pytest.approx((54, 42), abs=1)
    assert error < 1


def test_similar_views_count_once():
    measurement = FovMeasurement()
    fx = 600
    matrix = np.array([[fx, 0, 320], [0, fx, 240], [0, 0, 1]], float)
    frame = _view(_board(), matrix, np.zeros(3), np.array([-4, -2.5, 15.0]))
    assert measurement.add(frame) and measurement.add(frame)
    assert measurement.views == 1
    blank = np.full((HEIGHT, WIDTH, 3), 128, np.uint8)
    assert not measurement.add(blank)
    with pytest.raises(ValueError):
        FovMeasurement().result()


@pytest.fixture
def chessboard_camera(tmp_path):
    """A file camera playing views of the board, each for a quarter second."""
    from eyetek.camera import file_camera
    from eyetek.messages import CameraFrameHeader
    from eyetek.video_writer import StreamingVideoWriter

    path = str(tmp_path / "chessboard.mp4")
    timestamp = 1000
    with StreamingVideoWriter(path) as writer:
        for frame in _views(_camera_matrix((60, 46)), 20):
            for _ in range(5):
                header = CameraFrameHeader(
                    "00" * 8, timestamp, "s", 0, *frame.shape
                )
                writer.write(frame, header)
                timestamp += 50
    return file_camera(path, name="Chessboard")


def test_camera_measurement_session(
    make_engine, chessboard_camera, monkeypatch, tmp_path
):
    monkeypatch.setattr(
        sessions, "FovMeasurement", functools.partial(FovMeasurement, 5)
    )
    engine = make_engine([chessboard_camera])
    app = create_app(engine, webui_dir=str(tmp_path / "no-ui"))
    url = "ws://localhost:8080/api/v1/sessions/camera-fov"
    with TestClient(app, base_url="http://localhost:8080") as client:
        with client.websocket_connect(url) as ws:
            ws.send_json(dict(type="start"))
            assert ws.receive_json() == dict(type="state", state="acquiring")
            assert ws.receive_json() == dict(type="state", state="ready")
            progress = []
            while (msg := ws.receive_json())["type"] == "progress":
                progress.append(msg)
            assert msg["type"] == "result", msg
        assert progress[-1]["views"] == progress[-1]["needed"] == 5
        assert msg["fov"]["resolution"] == [WIDTH, HEIGHT]
        # Video compression blurs the corners a little
        assert msg["fov"]["degrees"] == pytest.approx([60, 46], abs=2)

        # The engine is given back
        status = engine.status()
        assert status.session is None
        assert status.pipeline.state == "stopped"
