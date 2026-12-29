#!/usr/bin/env python3
import faulthandler
import os
import platform
import sys

# Before the Qt imports, so a crash inside a compiled library (such as "Illegal instruction" on an older CPU)
# prints the Python line that was running, not just "core dumped". Windowed builds may have no stderr.
if sys.stderr is not None:
    faulthandler.enable()

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox

from rudechat4 import __version__
from rudechat4.Client.init_clients import initialize_clients  # Client Initialiser
from rudechat4.GUI.rude_first_run import FirstRun  # First Run Config Window
from rudechat4.Util.background import spawn
from rudechat4.Util import config_store, error_hook, exit_guard, single_instance  # Settings, converted from older versions at start-up; logs a stray error; ends a stuck exit; one copy at a time
from rudechat4.Util.event_loop import PUMP_SECONDS, LoopWatch, StallSampler, current_loop  # Finds or creates the asyncio loop, and times its passes
from rudechat4.Util.fonts import load_bundled_fonts  # Gives Qt the bundled monospace font
from rudechat4.Util.rude_logger import configure_logging  # Logging Initialiser
from rudechat4.global_variables import G_CONFIG_DIR, ICON_FILE
from rudechat4.rude_gui import RudeGui  # GUI

if platform.system() == "Darwin":
    from objc import lookUpClass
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
        self.colors_format_bar_action = self.colors_menu.addAction("Show Formatting Buttons")
        self.colors_format_bar_action.setCheckable(True)
        self.colors_format_bar_action.setChecked(False)
        self.colors_menu.addSeparator()
        self.colors_color_selector_action = self.colors_menu.addAction("Color Selector")
        self.colors_save_colors_action = self.colors_menu.addAction("Save Colors")
        self.colors_reset_colors_action = self.colors_menu.addAction("Reset Colors")

        self.dcc_menu = menu_bar.addMenu("DCC")
        self.dcc_transfers_action = self.dcc_menu.addAction("Transfers...")
        self.dcc_send_file_action = self.dcc_menu.addAction("Send File...")

        self.config_menu = menu_bar.addMenu("Config")
        self.config_edit_servers_action = self.config_menu.addAction("Edit Servers...")
        self.config_edit_gui_action = self.config_menu.addAction("Edit GUI")

    def show_mac_about_panel(self):
        NSApp = lookUpClass("NSApplication").sharedApplication()
        NSApp.orderFrontStandardAboutPanel_(None)

    def set_gui(self, gui_instance):
        """Store a reference to the RudeGui instance."""
        self.gui = gui_instance

    def app_state_changed(self, state):
        """Bring back a window hidden in the tray when its Dock icon is clicked (macOS)."""
        gui = self.gui
        if (state == Qt.ApplicationState.ApplicationActive and not self.isVisible()
                and gui is not None and not getattr(gui, 'shutting_down', False)):
            gui.restore_from_tray()

    def closeEvent(self, event):
        """Handle a request to close the window.

            A click on the window's close button comes from the system (``spontaneous``). With
            ``minimize_to_tray`` on it hides the window, or minimises it when there is no tray to
            get it back from. Anything else is the application or the desktop asking to quit
            (Cmd+Q, Dock Quit, logging off), and so is a close with ``minimize_to_tray`` off. Those
            run the normal shutdown, which sends QUIT, saves the history and then closes for real.
        """
        gui = self.gui
        if gui is None or getattr(gui, 'shutting_down', False):
            event.accept()  # Nothing to save, or the shutdown has finished and is closing this window.
            return

        event.ignore()
        if event.spontaneous() and getattr(gui, 'minimize_to_tray', False):
            gui.send_to_tray()
        else:
            gui.client_shutdown()

def __main__():
    # Python 3.14 no longer creates a loop on demand. Set one first, before anything can ask for it.
    loop = current_loop()

    app = QApplication(sys.argv)
    error_hook.install()  # Before any window: an error in a slot is logged, not fatal
    instance = single_instance.SingleInstance(G_CONFIG_DIR)
    match instance.acquire():
        case single_instance.HANDED_OFF:
            return 0   # RudeChat is already running, and has been asked to show its window
        case single_instance.BLOCKED:
            QMessageBox.warning(None, "RudeChat", "RudeChat seems to be running already, but it didn't answer.\n\n"
                                f"If it is not running, delete {os.path.join(G_CONFIG_DIR, single_instance.LOCK_NAME)} and start again.")
            return 1
    try:
        problems = config_store.initialise()
    except (config_store.SettingsError, OSError) as e:
        QMessageBox.critical(None, "RudeChat", f"RudeChat can't start with these settings, and has not changed them.\n\n{e}\n\n"
                             "Fix the file, or put settings.json.bak in its place.")
        instance.release()
        return 1
    if problems:
        QMessageBox.warning(None, "RudeChat", "\n\n".join(problems))
    app.setApplicationName("RudeChat4")
    app.setApplicationDisplayName("RudeChat4")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(ICON_FILE))
    app.setDesktopFileName("rudechat")   # Same as the rudechat.desktop the packages install: Wayland matches the window to it
    load_bundled_fonts()  # Before any window, so the first one can already use Hack
    first_run = FirstRun(app)
    if first_run.first_run_detect == 0 and not first_run.open_client_config_window():
        instance.release()
        return 0   # The user closed the first-run window without Start Client. Nothing is saved, and it comes back next time.

    root = Window()
    gui = RudeGui(root)
    root.set_gui(gui)
    root.setCentralWidget(gui)
    instance.activated.connect(gui.restore_from_tray)   # A second launch shows this window, even from the tray

    spawn(initialize_clients(gui), loop=loop)

    watch = LoopWatch(interval=PUMP_SECONDS, sampler=StallSampler().start())

    def qt_update():
        try:
            if not loop.is_running():  # Running already means a nested Qt loop is open inside a loop step.
                watch.before()
                loop.stop()
                loop.run_forever()
                watch.after()
        finally:
            loop.stop()
            QTimer.singleShot(round(PUMP_SECONDS * 1000), qt_update)

    QTimer.singleShot(round(PUMP_SECONDS * 1000), qt_update)
    root.show()
    if platform.system() == "Darwin":
        app.applicationStateChanged.connect(root.app_state_changed)
    code = app.exec()
    instance.release()
    exit_guard.start(code)  # A stuck thread must not leave the process running with no window
    return code

if __name__ == '__main__':
    sys.exit(__main__())