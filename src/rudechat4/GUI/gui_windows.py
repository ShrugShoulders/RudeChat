"""The other windows: pop-outs, DCC, settings, colours, channel list and user info. Mixed into ``RudeGui``."""
import logging
import os

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QInputDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from rudechat4.GUI.dcc_window import DccWindow
from rudechat4.GUI.list_window import ChannelListWindow
from rudechat4.GUI.rude_colours import RudeColours
from rudechat4.GUI.rude_config_gui import RudeConfigGui
from rudechat4.GUI.rude_config_server import RudeConfigServer
from rudechat4.GUI.rude_popout import RudePopout
from rudechat4.GUI.user_data_display import RudeUserData
from rudechat4.GUI.window_theme import apply_window_theme
from rudechat4.Util.background import spawn
from rudechat4.global_variables import G_CONFIG_DIR, ICON_FILE


class WindowsMixin:
    """The other windows: pop-outs, DCC, settings, colours, channel list and user info."""

    def join_clicked_channel(self, channel):
        """Run /join for a channel name the user clicked in the chat view or topic."""
        client = self.irc_client
        spawn(client.join_and_who(channel), name="join_clicked_channel", loop=client.loop)

    def show_dcc_window(self):
        """Open the DCC transfers window, or bring it forward."""
        if getattr(self, "dcc_window", None) is None:
            self.dcc_window = DccWindow(self)
        self.dcc_window.show()
        self.dcc_window.raise_()

    def dcc_changed(self, client):
        """A transfer changed. The window refreshes itself, but a new offer should be seen."""
        offers = sum(1 for c in self.clients.values() if getattr(c, "dcc", None) is not None for _ in c.dcc.waiting_offers())
        if offers > getattr(self, "dcc_offers_seen", 0) and getattr(self, "dcc_window", None) is None:
            self.show_dcc_window()
        self.dcc_offers_seen = offers

    def start_dcc_send(self, nickname=None, client=None):
        """Pick a user and a file, here in a Qt slot, so no dialog opens while the asyncio loop is running."""
        client = client or self.irc_client
        if client is None or client.dcc is None:
            return
        if not nickname:
            current = client.current_channel or ""
            suggestion = current if current and not current.startswith(tuple(client.chantypes)) and not current.startswith(("!", "=")) else ""
            nickname, ok = QInputDialog.getText(self, "DCC Send", "Send a file to which user?", text=suggestion)
            nickname = nickname.strip()
            if not ok or not nickname:
                return
        filename, _ = QFileDialog.getOpenFileName(self, f"Send a file to {nickname}")
        if filename:
            spawn(client.dcc_send(nickname, filename), name="dcc_send", loop=client.loop)

    def open_color_selector(self):
        self.flush_nickname_colors()  # The editor reads the file, so it must be current.
        self.color_selector = RudeColours(self.reset_nick_colors)

        self.color_selector.show()

    def append_to_pop_out_dict(self, user_or_chan):
        if self.irc_client.server_name not in self.popped_out_channels:
            self.popped_out_channels[self.irc_client.server_name] = []
        if user_or_chan not in self.popped_out_channels[self.irc_client.server_name]:
            self.popped_out_channels[self.irc_client.server_name].append(user_or_chan)

    def remove_from_pop_out_dict(self, user_or_chan, server_name=None):
        # Default to the active server. A pop-out passes its own server so closing it never touches another server's entry.
        server_name = server_name or self.irc_client.server_name
        if server_name in self.popped_out_channels:
            if user_or_chan in self.popped_out_channels[server_name]:
                self.popped_out_channels[server_name].remove(user_or_chan)
        self.pop_out_windows.pop((server_name, user_or_chan), None)

    def rename_pop_out(self, server_name, old, new):
        """A user whose chat is popped out changed nickname. The window keeps receiving under the new name."""
        if old == new or (server_name, new) in self.pop_out_windows:
            return  # With a window for the new name open already, both are left as they are.
        window = self.pop_out_windows.pop((server_name, old), None)
        if window is None:
            return
        self.pop_out_windows[(server_name, new)] = window
        widget, ui = window
        ui.channel = new
        widget.setWindowTitle(str(new))
        names = self.popped_out_channels.get(server_name, [])
        names[:] = [new if name == old else name for name in names]

    def open_pop_out_window(self, usrchannel):
        # pop_out_windows is keyed by (server_name, channel_or_nick) so two servers can both have #general.
        server_name = self.irc_client.server_name
        key = (server_name, usrchannel)
        if key in self.pop_out_windows:
            # Get the list of windows for the user channel
            windows_list = self.pop_out_windows[key]

            if windows_list:
                # Use the first window in the list
                window = windows_list[0]
                window.raise_()
                window.activateWindow()
                return

        # Create and store new popout window
        window = QWidget()
        ui = RudePopout()
        ui.parentGui = self
        ui.channel = usrchannel
        ui.server_name = server_name
        ui.irc_client = self.irc_client  # Set before setupUi, which loads messages and users from it
        ui.setupUi(window)
        window.setWindowTitle(str(usrchannel))
        window.resize(self.app_size[0], self.app_size[1])
        window.show()

        # Save reference to keep it alive
        self.pop_out_windows[key] = [window, ui]
        self.append_to_pop_out_dict(usrchannel)
        self.irc_client.update_gui_channel_list()
        self.force_click()
        if self.log_on:
            logging.info(f"Listed Pop Out Windows: {self.pop_out_windows}")

    def open_user_info(self, usr):
        try:
            self.user_info_window = QWidget()
            self.user_info_ui = RudeUserData(parent=self)
            self.user_info_ui.setupUi(self.user_info_window)

            # Set the title
            self.user_info_window.setWindowTitle(f"User Info - {usr}")

            # Retrieve WHO data if it exists
            who_info = self.irc_client.user_details(usr)
            if who_info:
                self.user_info_ui.set_user_data(who_info)

            # Show the user data window
            self.user_info_window.show()
        except Exception as e:
            logging.error(f"Error on open_user_info: {e}")

    def new_server_config_connect(self):
        try:
            files = os.listdir(G_CONFIG_DIR)
            config_files = [f for f in files if f.endswith(".rudeserver")]
            config_files.sort()
            for config in config_files:
                server_name = config.rsplit(".", 1)[0]
                config_path = os.path.join(G_CONFIG_DIR, config)
                if self.server_checker(server_name):
                    continue  # this file is already loaded
                if self.unchanged_since_skip(config_path):
                    continue  # it failed or was skipped before and hasn't been edited, so don't repeat the notice
                spawn(self.irc_client.connect_to_specific_server(server_name), loop=self.irc_client.loop)
        except Exception as e:
            logging.error(f"Error in new_server_config_connect: {e}")

    def open_client_config_window(self):
        existing = getattr(self, "server_settings_window", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return

        def after_config_window_close():
            # Reload configuration after the configuration window is closed
            try:
                # Each client is reloaded from the file it was loaded from, whatever that file is called.
                for server_name, irc_client in list(self.clients.items()):
                    config_path = getattr(irc_client, "config", None)
                    if not config_path or not os.path.isfile(config_path):
                        continue
                    try:
                        irc_client.reload_config(config_path)
                    except Exception as e:
                        # One bad file must not stop the others. The client keeps its old settings.
                        config = os.path.basename(config_path)
                        logging.error(f"Error reloading {config}: {e}")
                        self.insert_text_widget(f"Could not reload '{config}': {e}\nKeeping the previous settings.\n")
            except Exception as e:
                logging.error(f"Error in after_config_window_close: {e}")

            # Connect to new servers, if any
            self.new_server_config_connect()

        def close_window():
            window.close()

        def on_config_window_close():
            QTimer.singleShot(100, after_config_window_close)
            QTimer.singleShot(200, close_window)
            return

        window = QWidget()
        self.server_settings_window = window
        window.setWindowIcon(QIcon(ICON_FILE))
        window.setWindowTitle("Rude Server configuration")
        window.resize(450, 500)

        files = os.listdir(G_CONFIG_DIR)
        config_files = [f for f in files if f.endswith(".rudeserver")]
        config_files.sort()

        if not config_files:
            QMessageBox.warning(window, "Warning", "No configuration files found.")
            window.close()
            return

        window.layout = QVBoxLayout(window)
        window.setContentsMargins(0, 0, 0, 0)

        config_window = RudeConfigServer(window, os.path.join(G_CONFIG_DIR, config_files[0]), on_config_window_close)

        def on_config_change(event):
            selected_config_file = selected_config_file_var.currentText()
            config_window.load_file(os.path.join(G_CONFIG_DIR, selected_config_file))

        # Instruction label
        instruction_label = QLabel("To create a new config file change the Server Name, then change the data in the fields to match the new server, when apply is clicked the file is saved. Any newly added server(s) connects automatically. Please do not use spaces or periods in server names, you'll have a bad time.")
        instruction_label.setWordWrap(True)
        window.layout.addWidget(instruction_label)

        # Menu to choose configuration file
        selected_config_file_var = QComboBox()
        selected_config_file_var.addItems(config_files)
        selected_config_file_var.currentIndexChanged.connect(on_config_change)
        window.layout.addWidget(selected_config_file_var)

        window.layout.addWidget(config_window)

        save_button = QPushButton("Apply")
        save_button.clicked.connect(config_window.save_config)
        window.layout.addWidget(save_button)

        apply_window_theme(window, self)
        window.show()

    def open_gui_config_window(self):
        existing = getattr(self, "gui_settings_window", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return

        def after_config_window_close():
            self.read_config()
            self.apply_settings()

        def close_window():
            window.close()

        def on_config_window_close():
            QTimer.singleShot(100, after_config_window_close)
            QTimer.singleShot(200, close_window)
            return

        window = QWidget()
        self.gui_settings_window = window
        window.setWindowTitle("Rude GUI configuration")
        window.setWindowIcon(QIcon(ICON_FILE))
        window.resize(450, 500)

        config_file = os.path.join(G_CONFIG_DIR, 'gui_config.ini')

        window.layout = QVBoxLayout(window)
        window.setContentsMargins(0, 0, 0, 0)

        config_window = RudeConfigGui(window, config_file, on_config_window_close)

        window.layout.addWidget(config_window)

        save_button = QPushButton("Apply")
        save_button.clicked.connect(config_window.save_config)
        window.layout.addWidget(save_button)

        apply_window_theme(window, self)
        window.show()

    def show_channel_list_window(self):
        self.channel_window = ChannelListWindow(self, self.master)
        self.channel_window.show()
