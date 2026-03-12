import argparse
import cv2
import logging
import multiprocessing as mp
# import numpy as np
import signal
import sys
import time

from PySide6.QtCore import Qt, QObject, Slot, Signal
from PySide6.QtWidgets import QApplication, QLabel, QHBoxLayout, QWidget
from PySide6.QtGui import (
    # QBrush,
    # QColor,
    QImage,
    QPainter,
    QPen,
    QPixmap,
    )

from eyetek.common.multiproc import MainProgram, ZmqProcMethod

from . import __version__
from .addresses import CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR
from .camera import CameraFrameServer, list_opencv_cameras
from .landmarker import LandmarkDataServer, RESULT_TYPE_FACE, RESULT_TYPE_POSE
from .messages import CameraUid, CameraFrameHeader, LandmarkResultHeader
from .server import ServerMixin


logger = logging.getLogger(__name__)


class CameraListenerLoop(ZmqProcMethod):

    def __init__(self, *args, bridge=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = bridge

    def run(self, zmq_mgr):

        camera_socket = zmq_mgr.subscribe(CAMERA_PUB_ADDR)
        landmark_socket = zmq_mgr.subscribe(LANDMARK_PUB_ADDR)

        poller = zmq_mgr.get_poller(camera_socket, landmark_socket)

        while self.keep_running():

            events = dict(poller.poll(200))

            if camera_socket in events:
                cam_uid, header = camera_socket.recv_multipart()
                self.bridge.data_ready.emit(0, cam_uid, header)

            if landmark_socket in events:
                cam_uid, header = landmark_socket.recv_multipart()
                self.bridge.data_ready.emit(1, cam_uid, header)

        logger.debug('Exiting camera listener')


class CameraLabel(QLabel):
    """GUI‑side label that receives a NumPy frame via a signal."""

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self._frame = (None, None)
        self._face_result = (None, None)
        self._pose_result = (None, None)
        self._t = 0
        self._td = 1/30  # 30Hz

    def set_frame(self, frame, header):
        self._frame = (frame, header)
        self._throttled_draw()

    def set_face_result(self, result, header):
        self._face_result = (result, header)
        self._throttled_draw()

    def set_pose_result(self, result, header):
        self._pose_result = (result, header)
        self._throttled_draw()

    def _throttled_draw(self):
        t = time.perf_counter()
        if t - self._t >= self._td:
            self._t = t
            self._draw()

    def _headers_are_close(self, h1, h2):
        if None in (h1, h2):
            return False
        return abs(h1.timestamp - h2.timestamp) < 200

    def _draw_face_landmarks(self, painter, w, h):
        result, header = self._face_result
        landmarks, blendshapes, transforms = result

        painter.save()
        pen = QPen(Qt.GlobalColor.red, 4)
        painter.setPen(pen)
        painter.drawPointsNp(w*landmarks[:, 0], h*landmarks[:, 1])
        painter.restore()

    def _draw_pose_landmarks(self, painter, w, h):
        result, header = self._pose_result
        landmarks, world_landmarks = result

        painter.save()
        pen = QPen(Qt.GlobalColor.green, 8)
        painter.setPen(pen)
        painter.drawPointsNp(w*landmarks[:, 0], h*landmarks[:, 1])
        painter.restore()

    def _draw(self):
        frame, frame_header = self._frame
        if frame is None:
            return

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888)

        # Try drawing landmarks
        with QPainter(img) as painter:
            # painter.save()
            # painter.scale(1/w, 1/h)
            if self._headers_are_close(frame_header, self._face_result[1]):
                self._draw_face_landmarks(painter, w, h)
            if self._headers_are_close(frame_header, self._pose_result[1]):
                self._draw_pose_landmarks(painter, w, h)
            # painter.restore()

        self.setPixmap(QPixmap.fromImage(img).scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class SignalBridge(QObject):

    # For relaying camera or landmark ZMQ messages to Qt window
    data_ready = Signal(int, bytes, bytes)


class MonitorWindow(QWidget):

    def __init__(self, n_cams=3):
        super().__init__()
        self.setWindowTitle('Eyetek Monitor')
        layout = QHBoxLayout(self)

        self.bridge = SignalBridge()
        self.bridge.data_ready.connect(self.update_data)

        self.labels = []
        for i in range(n_cams):
            label = CameraLabel()
            layout.addWidget(label)
            self.labels.append(label)

        self.label_lookup = {}

        self.frame_server = CameraFrameServer()
        self.frame_server.start()

        self.landmark_server = LandmarkDataServer()
        self.landmark_server.start()

    def closeEvent(self, event):
        logger.debug('Closing monitor window')
        self.landmark_server.stop()
        self.frame_server.stop()
        super().closeEvent(event)

    @Slot(bytes, bytes)
    def update_data(self, type_, cam_uid, header):

        cam_uid = CameraUid.unpack(cam_uid)

        label = self.label_lookup.get(cam_uid, None)
        if not label:
            i = len(self.label_lookup)
            if i < len(self.labels):
                label = self.labels[i]
                self.label_lookup[cam_uid] = label
            else:
                logger.warning('Ignoring camera: %s', cam_uid)

        if type_ == 0:
            header = CameraFrameHeader.unpack(header)
            frame = self.frame_server.get_frame(header, copy=True)
            label.set_frame(frame, header)

        elif type_ == 1:
            header = LandmarkResultHeader.unpack(header)
            result = self.landmark_server.get_result(header, copy=True)
            if result is not None:
                if header.result_type == RESULT_TYPE_FACE:
                    label.set_face_result(result, header)
                elif header.result_type == RESULT_TYPE_POSE:
                    label.set_pose_result(result, header)


def sigint_handler(*args):
    QApplication.quit()  # qApp.quit()


class MonitorProgram(ServerMixin, MainProgram):

    def get_arg_parser(self):

        parser = argparse.ArgumentParser('eyetek-monitor')
        parser.add_argument(
            '--list-cameras',
            action='store_true',
            help='list all available cameras and exit')
        parser.add_argument(
            '-v', '--verbose',
            action='store_true',
            help='enable verbose output')
        parser.add_argument('--version', action='version', version=__version__)

        return parser

    def run(self, zmq_mgr, args=None):

        if args.list_cameras:
            for info in list_opencv_cameras():
                print(info)
            return

        signal.signal(signal.SIGINT, sigint_handler)

        app = QApplication([])
        win = MonitorWindow()
        win.resize(800, 400)

        self.init_server(zmq_mgr)
        self.start_thread(CameraListenerLoop, bridge=win.bridge)

        win.show()
        return app.exec()


def main():
    mp.set_start_method('spawn')
    prog = MonitorProgram()
    sys.exit(prog())
