import argparse
import cv2
import logging
import multiprocessing as mp
# import numpy as np
import signal
import sys

from PySide6.QtCore import Qt, QObject, Slot, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QHBoxLayout, QWidget

from eyetek.common.multiproc import MainProgram, ZmqProcMethod

from . import __version__
from .addresses import CAMERA_PUB_ADDR, LANDMARK_PUB_ADDR
from .camera import (
    unpack_frame_header,
    unpack_camera_uid,
    CameraFrameServer,
    list_opencv_cameras,
    )
from .landmarker import LandmarkDataServer
from .server import ServerMixin


logger = logging.getLogger(__name__)


class CameraListenerLoop(ZmqProcMethod):

    def __init__(self, *args, bridge=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = bridge

    def run(self, zmq_mgr):

        with self.new_exit_stack():

            camera_socket = zmq_mgr.subscribe(CAMERA_PUB_ADDR)
            landmark_socket = zmq_mgr.subscribe(LANDMARK_PUB_ADDR)

            poller = zmq_mgr.get_poller(camera_socket, landmark_socket)

            landmark_server = self.enter_context(LandmarkDataServer())

            while self.keep_running():

                events = dict(poller.poll(200))

                if camera_socket in events:
                    cam_uid, header = camera_socket.recv_multipart()
                    self.bridge.frame_ready.emit(cam_uid, header)

                if landmark_socket in events:
                    cam_uid, header = landmark_socket.recv_multipart()
                    data = landmark_server.get_result(header)
                    if data is not None:
                        print(cam_uid, len(data))

        logger.debug('Exiting camera listener')


class CameraLabel(QLabel):
    """GUI‑side label that receives a NumPy frame via a signal."""

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)

    def set_frame(self, frame):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888)
        self.setPixmap(QPixmap.fromImage(img).scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class SignalBridge(QObject):

    # For relaying camera frame ZMQ messages to Qt window
    frame_ready = Signal(bytes, bytes)


class MonitorWindow(QWidget):

    def __init__(self, n_cams=3):
        super().__init__()
        self.setWindowTitle('Eyetek Monitor')
        layout = QHBoxLayout(self)

        self.bridge = SignalBridge()
        self.bridge.frame_ready.connect(self.update_frames)

        self.labels = []
        for i in range(n_cams):
            label = CameraLabel()
            layout.addWidget(label)
            self.labels.append(label)

        self.label_lookup = {}

        self.frame_server = CameraFrameServer()
        self.frame_server.start()

    def closeEvent(self, event):
        logger.debug('Closing monitor window')
        self.frame_server.stop()
        super().closeEvent(event)

    @Slot(bytes, bytes)
    def update_frames(self, cam_uid, header):
        cam_uid = unpack_camera_uid(cam_uid)
        header = unpack_frame_header(header)
        # print(cam_uid, header)
        frame = self.frame_server.get_frame(header)
        # print(frame.shape)

        label = self.label_lookup.get(cam_uid, None)
        if not label:
            i = len(self.label_lookup)
            if i < len(self.labels):
                label = self.labels[i]
                self.label_lookup[cam_uid] = label
            else:
                logger.warning('Ignoring camera: %s', cam_uid)

        label.set_frame(frame)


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
