"""Desktop notifications that appear, can be clicked, and go away by themselves.

``QSystemTrayIcon.showMessage`` hands the desktop a 3 second hint and nothing else. GNOME ignores the hint and keeps
the notification in its list until someone clears it, a desktop with no tray icon shows nothing, and a click does
nothing. On Linux this module talks to the notification service itself (``org.freedesktop.Notifications``, over
QtDBus). It marks each notification transient, replaces the previous one from the same conversation instead of piling
up new ones, asks for it to be closed after a few seconds, closes it itself if the desktop ignores that, and reports a
click so the window can open the conversation. Where there is no service (macOS, Windows, a Linux desktop without
one), or the service refuses a call, the notification goes to the fallback, which is the tray balloon.
"""
import logging
import sys

from PyQt6.QtCore import QMetaType, QObject, QTimer, pyqtSlot

try:
    from PyQt6.QtDBus import QDBus, QDBusArgument, QDBusConnection, QDBusMessage
except ImportError:   # A Qt build without D-Bus
    QDBus = QDBusArgument = QDBusConnection = QDBusMessage = None

SERVICE = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
INTERFACE = "org.freedesktop.Notifications"
APP_NAME = "RudeChat"
APP_ICON = "rudechat"          # The icon the .deb installs. A name the theme doesn't have is ignored.
DEFAULT_ACTION = "default"     # What a click on the notification itself sends
TIMEOUT_MS = 5000
CLOSE_AFTER_MS = 500           # Extra time before we close one ourselves, so the desktop's own timeout wins when it works
BODY_LIMIT = 240
CALL_TIMEOUT_MS = 1000         # A notification service answers at once. Don't hold up the window for longer.


def clip(text, limit=BODY_LIMIT):
    """``text`` cut to ``limit`` characters, with an ellipsis when it was cut."""
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


class FreedesktopNotifications:
    """The notification service on the session bus. ``available`` says whether there is one to talk to."""

    def __init__(self, connection=None):
        self.connection = connection if connection is not None else QDBusConnection.sessionBus()

    def available(self):
        if not self.connection.isConnected():
            return False
        return bool(self.connection.interface().isServiceRegistered(SERVICE).value())

    def _call(self, member, arguments):
        message = QDBusMessage.createMethodCall(SERVICE, PATH, INTERFACE, member)
        message.setArguments(arguments)
        reply = self.connection.call(message, QDBus.CallMode.Block, CALL_TIMEOUT_MS)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            raise OSError(f"{member} failed: {reply.errorName()}: {reply.errorMessage()}")
        return reply

    def notify(self, replaces_id, summary, body, timeout_ms):
        """Show a notification, or replace the one numbered ``replaces_id``. Returns the number the service gave it."""
        # The service checks the types exactly: replaces_id is an unsigned integer and the actions an array of strings.
        replaces = QDBusArgument(int(replaces_id), QMetaType.Type.UInt.value)
        actions = QDBusArgument()
        actions.beginArray(QMetaType.Type.QString.value)
        for action in (DEFAULT_ACTION, "Open"):
            actions.add(action, QMetaType.Type.QString.value)
        actions.endArray()
        hints = {"transient": True, "desktop-entry": "rudechat"}
        reply = self._call("Notify", [APP_NAME, replaces, APP_ICON, summary, body, actions, hints, int(timeout_ms)])
        return int(reply.arguments()[0])

    def close(self, notification_id):
        self._call("CloseNotification", [QDBusArgument(int(notification_id), QMetaType.Type.UInt.value)])

    def listen(self, receiver):
        """Pass clicks and closes to ``receiver.on_action`` and ``receiver.on_closed``. False if the bus refused."""
        ok_action = self.connection.connect(SERVICE, PATH, INTERFACE, "ActionInvoked", receiver.on_action)
        ok_closed = self.connection.connect(SERVICE, PATH, INTERFACE, "NotificationClosed", receiver.on_closed)
        return bool(ok_action and ok_closed)


class DesktopNotifier(QObject):
    """Shows notifications and tells ``on_click(key)`` when one is clicked.

    ``key`` names the conversation, for example ``(server, channel)``. A new notification with the same key
    replaces the one still showing. ``fallback(key, title, body)`` shows it some other way when the service can't.
    """

    def __init__(self, on_click=None, fallback=None, transport=None, parent=None):
        super().__init__(parent)
        self.on_click = on_click
        self.fallback = fallback
        self.transport = transport if transport is not None else self.default_transport()
        self.shown = {}    # key -> number the service gave the notification
        self.keys = {}     # that number -> key
        self.timers = {}   # key -> the timer that closes it
        self.listening = False
        if self.transport is not None:
            try:
                self.listening = bool(self.transport.listen(self))
            except Exception as e:   # Clicks won't work. The notifications still do.
                logging.warning(f"Notification clicks are not available: {e}")
            if not self.listening:
                logging.info("Notification clicks are not available on this desktop")

    @staticmethod
    def default_transport():
        """The notification service on Linux and the BSDs when there is one, else None."""
        if QDBusConnection is None or not sys.platform.startswith(("linux", "freebsd", "openbsd", "netbsd")):
            return None
        try:
            transport = FreedesktopNotifications()
            return transport if transport.available() else None
        except Exception as e:
            logging.warning(f"No desktop notification service: {e}")
            return None

    def notify(self, key, title, body, timeout_ms=TIMEOUT_MS):
        """Show a notification. True when the desktop's service took it, False when the fallback did."""
        title, body = clip(title, 80), clip(body)
        if self.transport is not None:
            try:
                notification_id = self.transport.notify(self.shown.get(key, 0), title, body, timeout_ms)
            except Exception as e:
                # Most likely the service rejected the call. Say so once, and use the tray balloon from now on.
                logging.error(f"Desktop notifications over D-Bus failed, using the tray balloon instead: {e}")
                self.transport = None
            else:
                self.track(key, notification_id, timeout_ms)
                return True
        if self.fallback is not None:
            self.fallback(key, title, body)
        return False

    def track(self, key, notification_id, timeout_ms):
        old = self.shown.get(key)
        if old is not None and old != notification_id:
            self.keys.pop(old, None)
        self.shown[key] = notification_id
        self.keys[notification_id] = key
        timer = self.timers.get(key)
        if timer is None:
            timer = self.timers[key] = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda key=key: self.expire(key))
        timer.start(timeout_ms + CLOSE_AFTER_MS)   # A replacement starts the wait again

    def expire(self, key):
        """Close a notification the desktop left on screen or in its list."""
        notification_id = self.shown.pop(key, None)
        if notification_id is None:
            return
        self.keys.pop(notification_id, None)
        try:
            self.transport.close(notification_id)
        except Exception as e:
            logging.debug(f"Closing notification {notification_id}: {e}")

    def forget(self, notification_id):
        key = self.keys.pop(notification_id, None)
        if key is not None and self.shown.get(key) == notification_id:
            del self.shown[key]
            timer = self.timers.get(key)
            if timer is not None:
                timer.stop()

    @pyqtSlot("uint", str)
    def on_action(self, notification_id, action):
        key = self.keys.get(notification_id)
        if key is not None and action == DEFAULT_ACTION and self.on_click is not None:
            try:
                self.on_click(key)
            except Exception as e:
                logging.error(f"Exception opening a notification: {e}")

    @pyqtSlot("uint", "uint")
    def on_closed(self, notification_id, reason):
        self.forget(notification_id)
