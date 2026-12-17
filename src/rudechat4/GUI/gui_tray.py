"""The system tray icon and desktop notifications. Mixed into ``RudeGui``."""
import logging
import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from rudechat4.Util.background import spawn
from rudechat4.Util.rude_formatter import notification_text
from rudechat4.global_variables import G_SOURCE_DIR


class TrayMixin:
    """The system tray icon and desktop notifications."""

    # Tray Icon Management
    def create_tray_icon(self):
        # Create the tray icon
        icon_file = os.path.join(G_SOURCE_DIR, 'Resources/Icons/rude_icon_round_tray.png')
        self.tray_icon = QSystemTrayIcon()
        self.tray_icon.setIcon(QIcon(icon_file))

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

    def quit_from_tray(self):
        self.restore_from_tray()
        spawn(self.irc_client.tray_quit(), loop=self.irc_client.loop)

    def restore_from_tray(self):
        self.master.show()
        self.master.setWindowState(Qt.WindowState.WindowActive)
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
            self.tray_icon.showMessage("RudeChat", "Minimized to tray. Right-Click to show", QSystemTrayIcon.MessageIcon.Information, 3000)
            self.master.hide()  # Hide the window
            self.iconed = True

    def trigger_desktop_notification(self, sender, usrchan, message):
        try:
            if message is None:
                return

            # Check if app is in focus
            if QApplication.activeWindow() is not None:
                return  # App is in focus; skip notification

            # Check is a sender is given to determine message type.
            # Some desktops draw markup in a notification, so the text is made plain first.
            usrchan, message = notification_text(usrchan), notification_text(message)
            if sender is not None:
                self.tray_icon.showMessage("RudeChat", f"{usrchan}/{notification_text(sender)}: {message}", QSystemTrayIcon.MessageIcon.Information, 3000)
            else:
                self.tray_icon.showMessage("RudeChat", f"{usrchan}: {message}", QSystemTrayIcon.MessageIcon.Information, 3000)
        except Exception as e:
            logging.error(f"Exception triggering notification: {e}")
