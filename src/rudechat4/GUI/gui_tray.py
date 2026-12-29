"""The system tray icon and desktop notifications. Mixed into ``RudeGui``."""
import html
import logging
import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QIcon, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from rudechat4.GUI.desktop_notify import DesktopNotifier
from rudechat4.Util.rude_formatter import notification_text
from rudechat4.global_variables import G_SOURCE_DIR


TRAY_SIZES = (16, 22, 24, 32, 48, 64, 128)


def same_nick(first, second):
    """True when two names are the same nickname, ignoring case."""
    return str(first).casefold() == str(second).casefold()


def tray_icon_image():
    """The tray icon: the installed theme icon when there is one, else the app icon at the sizes trays ask for.

    Linux tray hosts (GNOME's AppIndicator, KDE, Cinnamon) choose their own size, and some draw a generic gear
    for an icon that has one size or no name. The `.deb` installs an icon called ``rudechat``, so that is tried
    first by name. The pixmaps follow, so a host that can't look the name up still has an image to scale.
    """
    icons = os.path.join(G_SOURCE_DIR, 'Resources', 'Icons')
    drawn = QPixmap(os.path.join(icons, 'rude_icon_round_tray.png'))   # Drawn by hand at 32 pixels
    large = QPixmap(os.path.join(icons, 'rude_icon_round.png'))
    icon = QIcon()
    for size in TRAY_SIZES:
        if size == 32 and not drawn.isNull():
            icon.addPixmap(drawn)
        elif not large.isNull():
            icon.addPixmap(large.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    return QIcon.fromTheme('rudechat', icon)


class TrayMixin:
    """The system tray icon and desktop notifications."""

    # Tray Icon Management
    def create_tray_icon(self):
        # Create the tray icon
        self.tray_icon = QSystemTrayIcon()
        self.tray_icon.setIcon(tray_icon_image())

        # Create context menu
        tray_menu = QMenu()

        # Set actions to the menu
        show_action = QAction("Show", self)
        quit_action = QAction("Quit", self)

        show_action.triggered.connect(self.restore_from_tray)
        quit_action.triggered.connect(self.quit_from_tray)

        tray_menu.addAction(show_action)
        tray_menu.addAction(quit_action)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.show()

        # Notifications go to the desktop's own service where there is one, and to the tray balloon where not.
        self.balloon_key = None
        self.notifier = DesktopNotifier(on_click=self.open_conversation, fallback=self.show_balloon)
        self.tray_icon.messageClicked.connect(self.balloon_clicked)

    def show_balloon(self, key, title, body):
        """The tray balloon, for a desktop with no notification service or one that refused the call."""
        self.balloon_key = key
        self.tray_icon.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 3000)

    def balloon_clicked(self):
        self.open_conversation(self.balloon_key)

    def open_conversation(self, key):
        """Bring the window back and show the conversation a notification was about. ``key`` is ``(server, channel)``."""
        self.restore_from_tray()
        server, channel = key if key else ("", "")
        if not server:
            return
        box = self.server_selector_box
        for index in range(box.count()):
            # An entry is the name, or "name - 23ms" once it has a ping.
            if box.itemText(index).split(' ', 1)[0] == server:
                if box.currentIndex() != index:
                    box.setCurrentIndex(index)   # on_server_change swaps in that server's client
                break
        if channel:
            self.force_click(channel)

    def quit_from_tray(self):
        self.restore_from_tray()
        self.client_shutdown("Client Quit")   # Needs no client, so it works whatever server is selected

    def restore_from_tray(self):
        self.master.show()
        # Only the minimised flag comes off: a window that was full screen or maximised comes back that way.
        state = self.master.windowState() & ~Qt.WindowState.WindowMinimized
        self.master.setWindowState(state | Qt.WindowState.WindowActive)
        self.master.raise_()
        self.master.activateWindow()
        self.iconed = False

    def tray_available(self):
        """True when there is a tray to restore the window from."""
        return QSystemTrayIcon.isSystemTrayAvailable() and self.tray_icon.isVisible()

    def send_to_tray(self):
        """Minimize the window to the system tray, or to the taskbar or Dock when there is no tray."""
        if not self.minimize_to_tray:
            return
        elif not self.tray_available():
            # Hiding the window here would leave nothing on screen to bring it back with.
            self.master.showMinimized()
        else:
            self.notifier.notify(("", ""), "RudeChat", "Minimized to tray. Click here, or right-click the tray icon, to show", timeout_ms=3000)
            self.master.hide()  # Hide the window
            self.iconed = True

    def trigger_desktop_notification(self, sender, usrchan, message, server=None):
        """Tell the user about a mention, a private message or a contact coming online, when the window isn't in front.

        ``usrchan`` is the channel, or the other person's nick in a private chat. ``server`` names the server tab, so a
        click on the notification can open the conversation.
        """
        try:
            if message is None:
                return

            # Check if app is in focus
            if QApplication.activeWindow() is not None:
                return  # App is in focus; skip notification

            # Some desktops draw markup in a notification body, so that text is made plain and escaped first.
            # A title is plain text already, so it only loses the codes.
            def title_text(text):
                return html.unescape(notification_text(text))

            if sender is None:
                title, body = "RudeChat", f"{notification_text(usrchan)}: {notification_text(message)}"
            elif same_nick(sender, usrchan):
                title, body = title_text(sender), notification_text(message)   # A private chat
            else:
                title, body = title_text(usrchan), f"{notification_text(sender)}: {notification_text(message)}"
            self.notifier.notify((server or "", usrchan or ""), title, body)
        except Exception as e:
            logging.error(f"Exception triggering notification: {e}")

