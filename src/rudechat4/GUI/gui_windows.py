"""The other windows: pop-outs, DCC, settings, colours, channel list and user info. Mixed into ``RudeGui``."""
import asyncio
import logging

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QMessageBox,
    QFileDialog, QInputDialog, QWidget,
)

from rudechat4.GUI.dcc_window import DccWindow
from rudechat4.GUI.list_window import ChannelListWindow
from rudechat4.GUI.rude_popout import RudePopout, pop_out_title
from rudechat4.GUI.settings_window import SettingsWindow
from rudechat4.GUI.user_data_display import RudeUserData
from rudechat4.GUI.window_theme import apply_window_theme
from rudechat4.Util import config_store
from rudechat4.Util.background import spawn


class WindowsMixin:
    """The other windows: pop-outs, DCC, settings, colours, channel list and user info."""

    def join_clicked_channel(self, channel):
        """Run /join for a channel name the user clicked in the chat view or topic."""
        client = self.irc_client
        spawn(client.join_then_show(channel), name="join_clicked_channel", loop=client.loop)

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

    def open_settings(self, tab):
        """Open the settings window on ``tab``, or bring the open one forward and switch to that tab."""
        self.flush_nickname_colors()  # The colour tab reads the file, so it must be current.
        problem = config_store.problem()
        if problem:
            QMessageBox.warning(None, "Settings", f"{problem}\n\nFix the file, or put settings.json.bak in its place.")
            return
        window = getattr(self, "settings_window", None)
        if window is None or not window.isVisible():
            window = SettingsWindow(self)
            self.settings_window = window
            apply_window_theme(window, self)
        window.show_tab(tab)
        window.show()
        window.raise_()
        window.activateWindow()

    def open_color_selector(self):
        self.open_settings("colours")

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
        if old == new:
            return
        if (server_name, new) in self.pop_out_windows:
            self.pop_out_windows[(server_name, new)][1].redraw()  # Two chats may just have become one
            return
        window = self.pop_out_windows.pop((server_name, old), None)
        if window is None:
            return
        self.pop_out_windows[(server_name, new)] = window
        widget, ui = window
        ui.channel = new
        widget.setWindowTitle(pop_out_title(new, server_name))
        if getattr(ui, 'docked', False):
            ui.dock_title.setText(pop_out_title(new, server_name))
        names = self.popped_out_channels.get(server_name, [])
        names[:] = [new if name == old else name for name in names]
        ui.user_list.pinned_channel = new
        if not getattr(ui, 'docked', False):
            ui.topic_label.setText(new, link_channels=False)
        ui.redraw()

    def ask_trust_certificate(self, server_name, host, port, reason, fingerprint):
        """Ask whether to trust a server's certificate that failed the usual checks. Returns a future that holds True
        for Trust and False for anything else. The box is not modal, so the event loop keeps running while it is open."""
        future = asyncio.get_running_loop().create_future()
        box = QMessageBox(QMessageBox.Icon.Warning, "Untrusted certificate", "", parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)  # The reason comes from the TLS library, the names from settings and the network
        box.setText(f"{server_name}: the certificate from {host}:{port} could not be verified.\n\nReason: {reason}")
        box.setInformativeText(f"SHA-256 fingerprint:\n{fingerprint}\n\n"
                               "Trust only if you know this server's certificate, for example your own server's. Trusting saves "
                               "the fingerprint, and RudeChat then connects only when the server shows exactly this certificate.")
        trust = box.addButton("Trust This Certificate", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Don't Connect", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.finished.connect(lambda _result: future.done() or future.set_result(box.clickedButton() is trust))
        box.open()
        return future

    def split_panes(self, server_name=None):
        """The ``(channel, widget, ui)`` of every split pane, for one server or all of them."""
        return [(key[1], window, ui) for key, (window, ui) in list(self.pop_out_windows.items())
                if getattr(ui, 'docked', False) and (server_name is None or key[0] == server_name)]

    def open_split_pane(self, usrchannel):
        """Show a channel or private chat in a pane beside the main chat, with its own entry box."""
        self.open_pop_out_window(usrchannel, docked=True)

    def close_split_panes(self, usrchannel=None):
        """Close the panes of the server on screen, or only the one for ``usrchannel``. Returns how many closed."""
        folded = self.irc_client.casefold(usrchannel) if usrchannel else None
        closed = 0
        for channel, _window, ui in self.split_panes(self.irc_client.server_name):
            if folded is None or self.irc_client.casefold(channel) == folded:
                ui.pop_in_window()
                closed += 1
        return closed

    def open_pop_out_window(self, usrchannel, docked=False):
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
        ui.docked = docked
        ui.irc_client = self.irc_client  # Set before setupUi, which loads messages and users from it
        ui.setupUi(window)
        window.setWindowTitle(pop_out_title(usrchannel, server_name))
        if docked:
            self.chat_columns.addWidget(window)  # Beside the chat. The splitter shares the room out.
        else:
            window.resize(self.app_size[0], self.app_size[1])
        window.show()

        # Save reference to keep it alive
        self.pop_out_windows[key] = [window, ui]
        self.append_to_pop_out_dict(usrchannel)
        self.irc_client.update_gui_channel_list()
        # A pane leaves the main view alone, unless it took the channel that was on screen
        if not docked or self.irc_client.casefold(self.irc_client.current_channel or '') == self.irc_client.casefold(usrchannel):
            self.force_click()
        if self.log_on:
            logging.info(f"Listed Pop Out Windows: {self.pop_out_windows}")

    async def open_query_from_pane(self, client, nickname):
        """Open a private chat picked in a pop-out's user list, and make sure it can be seen."""
        await client.command_parser(f"/query {nickname}")
        name = client.dm_name(nickname)
        entry = self.pop_out_windows.get((client.server_name, name))
        if entry:  # The chat has its own window or pane already
            entry[0].window().raise_()
            entry[0].window().activateWindow()
        elif self.irc_client is not client:  # Its tab is on a server that isn't on screen
            self.find_and_select_server(client.server_name)
            self.force_click(name)

    def open_user_info(self, usr, client=None):
        try:
            self.user_info_window = QWidget()
            self.user_info_ui = RudeUserData(parent=self)
            self.user_info_ui.setupUi(self.user_info_window)
            apply_window_theme(self.user_info_window, self)

            # Set the title
            self.user_info_window.setWindowTitle(f"User Info - {usr}")

            # Show what is already known, and ask the server for the rest
            client = client or self.irc_client
            ui = self.user_info_ui
            ui.set_user_data(client.user_details(usr) or {"nickname": usr})

            # Show the user data window
            self.user_info_window.show()
            if usr not in client.who_user_data and client.is_connected and not usr.startswith("="):  # = is a DCC chat
                spawn(self.fill_user_info(ui, client, usr), loop=client.loop)
        except Exception as e:
            logging.error(f"Error on open_user_info: {e}")

    async def fill_user_info(self, ui, client, usr):
        """Fill in a User Info window once the server has answered, unless another has replaced it."""
        if await client.lookup_user(usr) and self.user_info_ui is ui:
            ui.set_user_data(client.user_details(usr))

    def new_server_config_connect(self):
        try:
            for name in config_store.server_names():
                if self.server_checker(name):
                    continue  # already loaded
                if name in self.moving:
                    continue  # being renamed; it is loaded when its files have moved
                if self.unchanged_since_skip(name):
                    continue  # it failed or was skipped before and hasn't been edited, so don't repeat the notice
                spawn(self.irc_client.connect_to_specific_server(name), loop=self.irc_client.loop)
        except Exception as e:
            logging.error(f"Error in new_server_config_connect: {e}")

    def open_client_config_window(self):
        self.open_settings("servers")

    def open_gui_config_window(self):
        self.open_settings("appearance")

    def apply_app_settings(self):
        """Put saved app settings into effect."""
        self.read_config()
        self.apply_settings()

    def apply_server_settings(self):
        """Put saved server settings into effect, and connect to servers that are new."""
        try:
            # Each client is reloaded from the settings it was loaded from, whatever they are called.
            for server_name, irc_client in list(self.clients.items()):
                name = getattr(irc_client, "config", None)
                try:
                    if not name or not config_store.server_exists(name):
                        continue
                    irc_client.reload_config(name)
                except Exception as e:
                    # One bad server must not stop the others. The client keeps its old settings.
                    logging.error(f"Error reloading {name}: {e}")
                    self.insert_text_widget(f"Could not reload '{name}': {e}\nKeeping the previous settings.\n")
        except Exception as e:
            logging.error(f"Error in apply_server_settings: {e}")

        # Connect to new servers, if any
        self.new_server_config_connect()

    def show_channel_list_window(self, client):
        """Open an empty /list window for ``client``'s server, closing any earlier one."""
        old = getattr(self, "channel_window", None)
        if old is not None:
            old.close()
        self.channel_list_client = client  # Only its replies are collected, and Join goes to it
        self.download_channel_list.clear()
        self.channel_window = ChannelListWindow(self, self.master)
        self.channel_window.setWindowTitle(f"Channel List - {client.server_name}")
        self.channel_window.show()
