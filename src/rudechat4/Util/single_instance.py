#!/usr/bin/env python3
"""Lets only one RudeChat run per settings folder, and lets a second launch bring the first one forward.

Two copies share the settings and the chat history, so the second would overwrite the first one's files and
collide with its nickname on every server. The first copy holds a lock file in the settings folder. The lock is
Qt's ``QLockFile``, which knows the process that made it: if that process has died (a crash, a kill), the lock is
stale and the next launch takes it over, so a crash never locks the user out. The first copy also listens on a local
socket. A second launch that finds the lock held tells that socket to show its window, which matters when the first
copy is hidden in the tray, and then exits.
"""
import hashlib
import logging
import os

from PyQt6.QtCore import QLockFile, QObject, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

LOCK_NAME = "rudechat.lock"
SHOW = b"show\n"
TIMEOUT_MS = 1500

STARTED = "started"        # This is the only copy. Carry on.
HANDED_OFF = "handed_off"  # Another copy is running and was asked to show its window. Quit quietly.
BLOCKED = "blocked"        # The lock is held, but nothing answered. Tell the user, and quit.


def socket_name(folder):
    """A name for the local socket that is the same for one settings folder and differs between folders and users.

    On Linux the name is a file in a shared temporary folder, so it must not be the same for every user.
    """
    return "rudechat-" + hashlib.sha1(os.path.abspath(folder).encode("utf-8")).hexdigest()[:16]


class SingleInstance(QObject):
    """Holds the lock for ``folder``. ``activated`` is emitted when a later launch asks this copy to show itself."""

    activated = pyqtSignal()

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.lock = QLockFile(os.path.join(folder, LOCK_NAME))
        self.lock.setStaleLockTime(0)   # A long-running program: only a dead process makes a lock stale
        self.server = None
        self.name = socket_name(folder)

    def acquire(self):
        """``STARTED``, ``HANDED_OFF`` or ``BLOCKED`` (the module's constants)."""
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        if self.lock.tryLock(0):
            self.listen()
            return STARTED
        if self.ask_to_show():
            return HANDED_OFF
        return BLOCKED

    def listen(self):
        """Answer later launches. A failure only means a second launch can't bring this window forward."""
        QLocalServer.removeServer(self.name)   # A socket file left by a crash. We hold the lock, so it is stale.
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self.on_connection)
        if not self.server.listen(self.name):
            logging.warning(f"Could not listen for a second launch: {self.server.errorString()}")
            self.server = None

    def ask_to_show(self):
        """Tell the running copy to show its window. True when something took the message."""
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(TIMEOUT_MS):
            return False
        socket.write(SHOW)
        sent = socket.waitForBytesWritten(TIMEOUT_MS)
        socket.disconnectFromServer()
        return sent

    def on_connection(self):
        while self.server is not None and self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self.read(s))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                self.read(socket)

    def read(self, socket):
        data = bytes(socket.readAll())
        if data.startswith(SHOW.strip()):
            self.activated.emit()

    def release(self):
        """Give the lock up. Safe to call twice."""
        if self.server is not None:
            self.server.close()
            self.server = None
        self.lock.unlock()
