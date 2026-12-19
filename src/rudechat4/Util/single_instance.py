#!/usr/bin/env python3
"""Lets only one RudeChat run per settings folder, and lets a second launch bring the first one forward.

Two copies share the settings and the chat history, so the second would overwrite the first one's files and
collide with its nickname on every server. The first copy holds a lock file in the settings folder. The lock is
Qt's ``QLockFile``, which knows the process that made it: if that process has died (a crash, a kill), the lock is
stale and the next launch takes it over, so a crash never locks the user out.

The first copy also listens on a loopback socket and writes its port and a random token to ``rudechat.port``, a
file only its owner can read. A second launch that finds the lock held connects, sends the token, and waits for
"ok"; the first copy then shows its window, which matters when it is hidden in the tray. The second launch exits.
Only the standard library is used for this: ``PyQt6.QtNetwork`` would add a dependency on the Kerberos library to
every package.
"""
import logging
import os
import secrets
import socket
import threading

from PyQt6.QtCore import QLockFile, QObject, pyqtSignal

LOCK_NAME = "rudechat.lock"
PORT_NAME = "rudechat.port"
TIMEOUT = 1.5

STARTED = "started"        # This is the only copy. Carry on.
HANDED_OFF = "handed_off"  # Another copy is running and was asked to show its window. Quit quietly.
BLOCKED = "blocked"        # The lock is held, but nothing answered. Tell the user, and quit.


class SingleInstance(QObject):
    """Holds the lock for ``folder``. ``activated`` is emitted when a later launch asks this copy to show itself."""

    activated = pyqtSignal()

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.lock = QLockFile(os.path.join(folder, LOCK_NAME))
        self.lock.setStaleLockTime(0)   # A long-running program: only a dead process makes a lock stale
        self.port_file = os.path.join(folder, PORT_NAME)
        self.server = None
        self.token = ""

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
        try:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.bind(("127.0.0.1", 0))
            server.listen(4)
            self.token = secrets.token_hex(16)
            # Written only after listening, and replacing the file a crashed copy left behind
            descriptor = os.open(self.port_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as f:
                f.write(f"{server.getsockname()[1]} {self.token}\n")
        except OSError as e:
            logging.warning(f"Could not listen for a second launch: {e}")
            return
        self.server = server
        threading.Thread(target=self.serve, args=(server,), daemon=True, name="single_instance").start()

    def serve(self, server):
        """Runs on its own thread until the socket is closed."""
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return   # Closed by release()
            with client:
                try:
                    client.settimeout(TIMEOUT)
                    line = client.recv(256).decode("ascii", "replace").strip()
                    if secrets.compare_digest(line, f"show {self.token}"):
                        client.sendall(b"ok\n")
                        self.activated.emit()   # Queued to the main thread: this object lives there
                except (OSError, ValueError):
                    pass

    def ask_to_show(self):
        """Tell the running copy to show its window. True when it said "ok"."""
        try:
            with open(self.port_file, encoding="utf-8") as f:
                port, token = f.read().split()
            with socket.create_connection(("127.0.0.1", int(port)), timeout=TIMEOUT) as connection:
                connection.settimeout(TIMEOUT)
                connection.sendall(f"show {token}\n".encode("ascii"))
                return connection.recv(16).strip() == b"ok"
        except (OSError, ValueError):
            return False

    def stop_listening(self):
        """Stop answering later launches and remove the port file. Safe to call twice."""
        server, self.server = self.server, None
        if server is None:
            return
        try:
            server.shutdown(socket.SHUT_RDWR)   # Wakes the thread blocked in accept(); close() alone does not on Linux
        except OSError:
            pass   # Some systems refuse it for a listening socket; close() is enough there
        server.close()
        try:
            os.remove(self.port_file)
        except OSError:
            pass

    def release(self):
        """Give the lock up. Safe to call twice."""
        self.stop_listening()
        self.lock.unlock()
