"""
One app at a time. The first takes a lock file in Eyetek's data folder (so
each user has their own, and so does each EYETEK_HOME); Qt's lock files
know a crashed holder by its process id. It then listens on a local socket
(a named pipe on Windows). A second launch, e.g. someone clicking the
shortcut again because they lost the browser tab, can't take the lock: it
asks the first, through the socket, to open Eyetek, and quits.

The lock, not the socket, decides: two launches at once (login and a
click) would both find no socket, and the second's removeServer would
take the first's.
"""

import hashlib
import logging
import os
import time

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from eyetek.common.system import get_app_dir


logger = logging.getLogger(__name__)

CONNECT_MS = 500
ASK_FOR_S = 3.0  # the first may still be starting: its socket comes soon
OPEN = b"open\n"


def server_name(app_dir=None):
    # Short: a socket's path has room for ~100 bytes on macOS
    digest = hashlib.sha256((app_dir or get_app_dir()).encode()).hexdigest()
    return f"eyetek-app-{digest[:16]}"


def claim(app_dir=None):
    """The lock, held until the app quits; None if another app has it."""
    lock = QLockFile(os.path.join(app_dir or get_app_dir(), "app.lock"))
    lock.setStaleLockTime(0)  # stale only once its holder is gone
    return lock if lock.tryLock(0) else None


def ask_running(name, wait_s=ASK_FOR_S):
    """
    Ask the running app to open Eyetek. Whether it answered within
    `wait_s` (it may be starting, without its socket yet).
    """
    end = time.monotonic() + wait_s
    while True:
        socket = QLocalSocket()
        socket.connectToServer(name)
        if socket.waitForConnected(CONNECT_MS):
            socket.write(OPEN)
            socket.waitForBytesWritten(CONNECT_MS)
            socket.disconnectFromServer()
            # Until it's gone through: this process may quit right after
            if socket.state() != QLocalSocket.UnconnectedState:
                socket.waitForDisconnected(CONNECT_MS)
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)


class Instance(QObject):
    """The first app's socket: `opened` fires when another launch asks."""

    opened = Signal()

    def __init__(self, name):
        super().__init__()
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._connected)
        # Holding the lock, any socket by this name is a crashed app's
        QLocalServer.removeServer(name)
        if not self.server.listen(name):
            logger.warning(
                "Can't listen for other launches: %s",
                self.server.errorString(),
            )

    def _connected(self):
        # The sockets are the server's children, and go with it: deleting
        # one sooner (deleteLater) can delete it twice, when the server goes
        # first. A launch asking leaves one, a few bytes.
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self._read(s))
            if socket.bytesAvailable():  # it came with the connection
                self._read(socket)

    def _read(self, socket):
        if bytes(socket.readAll()).startswith(OPEN.strip()):
            self.opened.emit()
        socket.close()

    def close(self):
        self.server.close()
