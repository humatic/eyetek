import argparse
import cv2
import logging
import multiprocessing as mp
# import numpy as np
import signal
import sys
import time

from collections import deque
from PySide6.QtCore import Qt, QObject, Slot, Signal
from PySide6.QtWidgets import QApplication, QLabel, QHBoxLayout, QWidget
from PySide6.QtGui import (
    QBrush,
    # QColor,
    QImage,
    QPainter,
    QPen,
    QPixmap,
    )

from eyetek.common import BadInput, MainProgram, ZmqProcMethod

from . import __version__
from .camera import CameraFrameServer, list_opencv_cameras
from .event_proxy import subscribe_events, unpack_event_message
from .landmarker import LandmarkDataServer
from .messages import CameraFrameHeader, LandmarkResultHeader
from .recorder import OutputRecorder, validate_out_path
from .server import ServerMixin


logger = logging.getLogger(__name__)


class CameraListenerLoop(ZmqProcMethod):

    def __init__(self, *args, bridge=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = bridge

    def run(self, zmq_mgr):
        socket = subscribe_events(
            zmq_mgr,
            camera_frame=True,
            face_result=True,
            pose_result=True,
            )
        while self.keep_running():
            if socket.poll(200):
                msg_type, msg = socket.recv_multipart()
                self.bridge.data_ready.emit(msg_type, msg)


def _iter_common_2(arr1, arr2):
    for tup1 in arr1:
        for tup2 in arr2:
            if tup1[1].timestamp == tup2[1].timestamp:
                yield tup1, tup2


def _iter_common_3(arr1, arr2, arr3):
    for tup1 in arr1:
        for tup2, tup3 in _iter_common_2(arr2, arr3):
            if tup1[1].timestamp == tup2[1].timestamp:
                yield tup1, tup2, tup3


class CameraLabel(QLabel):

    pen_face_1 = QPen(QBrush(Qt.GlobalColor.black), 3.5, c=Qt.RoundCap)
    pen_face_2 = QPen(QBrush(Qt.GlobalColor.red), 2, c=Qt.RoundCap)
    pen_pose_1 = QPen(QBrush(Qt.GlobalColor.black), 7, c=Qt.RoundCap)
    pen_pose_2 = QPen(QBrush(Qt.GlobalColor.green), 5, c=Qt.RoundCap)

    def __init__(self, show_face=False, show_pose=False):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.show_face = show_face
        self.show_pose = show_pose

        self._frames = deque(maxlen=15)  # (frame, header)
        self._face_results = deque(maxlen=15)  # (result, header)
        self._pose_results = deque(maxlen=15)  # (result, header)
        self._t = 0
        self._td = 1/30  # 30Hz

    def set_frame(self, frame, header):
        self._frames.appendleft((frame, header))
        self._throttled_draw()

    def set_face_result(self, result, header):
        self._face_results.appendleft((result, header))
        self._throttled_draw()

    def set_pose_result(self, result, header):
        self._pose_results.appendleft((result, header))
        self._throttled_draw()

    def _throttled_draw(self):
        t = time.perf_counter()
        if t - self._t >= self._td:
            self._t = t
            self._draw()

    def _draw_face_landmarks(self, painter, face_result, w, h):

        result, header = face_result
        if result is None:
            return
        landmarks, blendshapes, transforms = result

        painter.save()

        painter.setPen(self.pen_face_1)
        painter.drawPointsNp(w*landmarks[:, 0], h*landmarks[:, 1])

        painter.setPen(self.pen_face_2)
        painter.drawPointsNp(w*landmarks[:, 0], h*landmarks[:, 1])

        painter.restore()

    def _draw_pose_landmarks(self, painter, pose_result, w, h):

        result, header = pose_result
        if result is None:
            return
        landmarks, world_landmarks = result

        painter.save()

        painter.setPen(self.pen_pose_1)
        painter.drawPointsNp(w*landmarks[:, 0], h*landmarks[:, 1])

        painter.setPen(self.pen_pose_2)
        painter.drawPointsNp(w*landmarks[:, 0], h*landmarks[:, 1])

        painter.restore()

    def _draw(self):

        if not len(self._frames):
            return

        frame, face_result, pose_result = None, None, None
        if self.show_face and self.show_pose:

            common = next(_iter_common_3(
                self._frames, self._face_results, self._pose_results), None)
            if common is None:
                return
            frame, face_result, pose_result = common

        elif self.show_face:

            common = next(_iter_common_2(
                self._frames, self._face_results), None)
            if common is None:
                return
            frame, face_result = common

        elif self.show_pose:

            common = next(_iter_common_2(
                self._frames, self._pose_results), None)
            if common is None:
                return
            frame, pose_result = common

        else:
            # Show latest frame
            frame = self._frames[0]

        # Draw camera frame
        frame, frame_header = frame
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888)

        # Try drawing landmarks
        with QPainter(img) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            if face_result:
                self._draw_face_landmarks(painter, face_result, w, h)
            if pose_result:
                self._draw_pose_landmarks(painter, pose_result, w, h)

        self.setPixmap(QPixmap.fromImage(img).scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class SignalBridge(QObject):

    # For relaying camera or landmark ZMQ messages to Qt window
    data_ready = Signal(bytes, bytes)


class MonitorWindow(QWidget):

    def __init__(self, show_face=False, show_pose=False, n_cams=3):
        super().__init__()

        self.setWindowTitle('Eyetek Monitor')
        layout = QHBoxLayout(self)

        self.bridge = SignalBridge()
        self.bridge.data_ready.connect(self.update_data)

        self.labels = []
        for i in range(n_cams):
            label = CameraLabel(show_face=show_face, show_pose=show_pose)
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
    def update_data(self, msg_type, msg):

        msg = unpack_event_message(msg_type, msg)
        cam_uid = msg.camera

        label = self.label_lookup.get(cam_uid, None)
        if not label:
            i = len(self.label_lookup)
            if i < len(self.labels):
                label = self.labels[i]
                self.label_lookup[cam_uid] = label
            else:
                logger.warning('Ignoring camera: %s', cam_uid)

        if isinstance(msg, CameraFrameHeader):
            frame = self.frame_server.get_frame(msg, copy=True)
            label.set_frame(frame, msg)

        elif isinstance(msg, LandmarkResultHeader):
            result = self.landmark_server.get_result(msg, copy=True)
            if msg.is_face_result:
                label.set_face_result(result, msg)
            elif msg.is_pose_result:
                label.set_pose_result(result, msg)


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
            '-o', '--out-path',
            type=str,
            help='record and save output to a folder')
        # parser.add_argument(
        #     '--overwrite',
        #     action='store_true',
        #     help='overwrite any pre-existing output')
        parser.add_argument(
            '-l', '--show-landmarks',
            action='store_true',
            help='display face and pose landmarks')
        parser.add_argument(
            '--show-face',
            action='store_true',
            help='display face landmarks')
        parser.add_argument(
            '--show-pose',
            action='store_true',
            help='display pose landmarks')
        parser.add_argument(
            '-v', '--verbose',
            action='store_true',
            help='enable verbose output')
        parser.add_argument('--version', action='version', version=__version__)

        return parser

    def run(self, zmq_mgr, args=None):

        # Find and list available cameras
        camera_list = list_opencv_cameras()
        if args.list_cameras:
            for info in camera_list:
                print(info)
            return

        # Validate output path
        out_path = args.out_path
        if out_path:
            try:
                out_path = validate_out_path(out_path)
            except OSError as e:
                raise BadInput(e)

        signal.signal(signal.SIGINT, sigint_handler)

        app = QApplication([])
        win = MonitorWindow(
            show_face=(args.show_landmarks or args.show_face),
            show_pose=(args.show_landmarks or args.show_pose),
            n_cams=len(camera_list),
            )
        win.resize(800, 400)

        self.init_server(zmq_mgr)
        self.start_thread(CameraListenerLoop, bridge=win.bridge)

        if out_path:
            self.start_proc(OutputRecorder, out_path=out_path)

        win.show()
        return app.exec()


def main():
    mp.set_start_method('spawn')
    prog = MonitorProgram()
    sys.exit(prog())
