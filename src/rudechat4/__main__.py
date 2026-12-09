#!/usr/bin/env python3
from rudechat4.shared_imports import *
from rudechat4.global_variables import *

from rudechat4.rude_gui import RudeGui # GUI

from rudechat4.Client.init_clients import initialize_clients # Client Initialiser

from rudechat4.GUI.rude_first_run import FirstRun # First Run Config Window

from rudechat4.Util.copy_configs import CopyConfigs # Config Copy Function
from rudechat4.Util.rude_logger import configure_logging # Logging Initialiser
from rudechat4.Util.event_loop import current_loop # Finds or creates the asyncio loop
"""
GPL-3.0 License

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""

class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self._createMenuBar()
        self.gui = None
        self.setWindowIcon(QIcon(ICON_FILE))
        configure_logging()

    def _createMenuBar(self):
        menu_bar = self.menuBar()
        menu_bar.setNativeMenuBar(True)

        if platform.system() == "Darwin":
            app_menu = menu_bar.addMenu("App")
            about_action = app_menu.addAction("About")
            about_action.triggered.connect(self.show_mac_about_panel)

        self.chat_menu = menu_bar.addMenu("Chat")
        self.chat_upload_file_action = self.chat_menu.addAction("Upload File...")
        self.chat_upload_file_action.setEnabled(False)
        self.chat_clear_chat_action = self.chat_menu.addAction("Clear Chat")
        self.chat_reload_macros_action = self.chat_menu.addAction("Reload Macros")

        self.colors_menu = menu_bar.addMenu("Colors")
        self.colors_color_selector_action = self.colors_menu.addAction("Color Selector")
        self.colors_save_colors_action = self.colors_menu.addAction("Save Colors")
        self.colors_reset_colors_action = self.colors_menu.addAction("Reset Colors")

        self.config_menu = menu_bar.addMenu("Config")
        self.config_edit_servers_action = self.config_menu.addAction("Edit Servers...")
        self.config_edit_gui_action = self.config_menu.addAction("Edit GUI")

    def show_mac_about_panel(self):
        NSApp = lookUpClass("NSApplication").sharedApplication()
        NSApp.orderFrontStandardAboutPanel_(None)

    def set_gui(self, gui_instance):
        """Store a reference to the RudeGui instance."""
        self.gui = gui_instance

    def closeEvent(self, event):
        """Handle the window close event (when X is clicked)."""
        if self.gui and hasattr(self.gui, 'minimize_to_tray'):
            if self.gui.minimize_to_tray:
                event.ignore()
                self.gui.send_to_tray()

            else:
                self.on_app_exit()
                event.accept()
        else:
            self.on_app_exit()
            event.accept()

    def on_app_exit(self):
        """Custom function that runs when the user clicks 'X'."""
        if self.gui and getattr(self.gui, 'shutting_down', False):
            return  # /quit and the tray menu already saved everything

        if self.gui and hasattr(self.gui, 'irc_client'):
            irc_client = self.gui.irc_client
            logging.info("Saving IRC client data before closing...")

            # Save Messages
            if hasattr(irc_client, 'save_channel_messages'):
                for server_name, irc_client in self.gui.clients.items():
                    irc_client.loop.create_task(irc_client.save_channel_messages())
                    logging.info(f"IRC messages: {server_name} saved")
            else:
                logging.info("Warning: irc_client has no save_channel_messages() method.")

            logging.info("Cleanup complete.")

def __main__():
    # Python 3.14 no longer creates a loop on demand. Set one first, before anything can ask for it.
    loop = current_loop()

    CopyConfigs()
    app = QApplication(sys.argv)
    app.setApplicationName("RudeChat4")
    app.setApplicationDisplayName("RudeChat4")
    app.setApplicationVersion("4.2.0")
    app.setWindowIcon(QIcon(ICON_FILE))
    app.setDesktopFileName("rudechat4")
    first_run = FirstRun(app)
    if first_run.first_run_detect == 0:
        first_run.open_client_config_window()

    root = Window()
    gui = RudeGui(root)
    root.set_gui(gui)
    root.setCentralWidget(gui)

    loop.create_task(initialize_clients(gui))

    def qt_update():
        try:
            if not loop.is_running():  # Running already means a nested Qt loop is open inside a loop step.
                loop.stop()
                loop.run_forever()
        finally:
            loop.stop()
            QTimer.singleShot(100, qt_update)

    QTimer.singleShot(100, qt_update)
    root.show()
    app.exec()

if __name__ == '__main__':
    sys.exit(__main__())