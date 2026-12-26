#!/usr/bin/env python3
"""User list widget with a right-click menu of per-user actions."""
import logging

from PyQt6.QtCore import QEvent, QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QListWidget, QMenu

from rudechat4.Util.background import spawn

class RudeUserListWidget(QListWidget):
    """List of users in a channel, with a context menu for actions on one of them.

        In the main window ``parent`` is the ``RudeGui`` and the list follows whichever client
        and channel are on screen. A pop-out passes the ``RudeGui`` as ``gui``, and its own
        ``client`` and ``channel``, which are used instead, so its menu acts on its own server. Mode prefixes (such as ``@`` or
        ``+``) shown in the list are stripped before an action is run on a nickname.
    """
    MAX_NICK_CHARS = 16  # Width of the list, in characters of its own font. Longer names scroll sideways.

    width_changed = pyqtSignal(int)  # The width that fits the font, when the font changes

    def __init__(self, parent=None, client=None, channel=None, fixed_width=True, gui=None):
        """Enable the custom context menu and keep references to the GUI, client and channel."""
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)
        self.gui = gui if gui is not None else parent  # The main window. A pop-out's parent is its own widget
        self.pinned_client = client
        self.pinned_channel = channel
        self.fixed_width = fixed_width  # A pop-out holds it. In the main window a divider sets the width.
        self.setTextElideMode(Qt.TextElideMode.ElideNone)  # Keep the whole nickname and scroll to reach the end of it
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.apply_width()

    def list_width(self):
        """The width of the list: MAX_NICK_CHARS characters plus the frame and a vertical scroll bar."""
        text = self.fontMetrics().horizontalAdvance('n') * self.MAX_NICK_CHARS
        return text + 2 * self.frameWidth() + self.verticalScrollBar().sizeHint().width() + 8

    def apply_width(self):
        """Hold the list at one width whatever names are in it, or report the width where a divider sets it."""
        width = self.list_width()
        if self.fixed_width:
            self.setFixedWidth(width)
        self.width_changed.emit(width)

    def changeEvent(self, event):
        """A new font or style sheet changes how wide a character is."""
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, 'fixed_width'):
            self.apply_width()

    @property
    def irc_client(self):
        return self.pinned_client if self.pinned_client is not None else self.gui.irc_client

    @property
    def channel(self):
        return self.pinned_channel if self.pinned_client is not None else self.gui.irc_client.current_channel

    def selected_nickname(self):
        """Return the selected user without mode prefixes, or None."""
        item = self.currentItem()
        if not item:
            return None
        return item.text().lstrip(''.join(self.irc_client.mode_values))

    def show_context_menu(self, pos: QPoint):
        """Displays user list context menu"""
        menu = QMenu(self)

        # Init the actions
        open_user_dm = QAction("Open DM", self)
        whois_user = QAction("whois", self)
        ignore_action = QAction("Ignore User", self)
        unignore_action = QAction("Unignore User", self)
        kick_action = QAction("Kick User", self)
        open_user_data_action = QAction("User Data", self)
        dcc_send_action = QAction("DCC Send File...", self)
        dcc_chat_action = QAction("DCC Chat", self)

        # Connect actions to methods
        open_user_dm.triggered.connect(self.open_dm_with_user)
        whois_user.triggered.connect(self.whois_the_user)
        ignore_action.triggered.connect(self.ignore_user)
        unignore_action.triggered.connect(self.unignore_user)
        kick_action.triggered.connect(self.kick_user_from_channel)
        open_user_data_action.triggered.connect(self.open_user_data_window)
        dcc_send_action.triggered.connect(self.dcc_send_file)
        dcc_chat_action.triggered.connect(self.dcc_chat)

        # Add meu actions
        menu.addAction(open_user_dm)
        menu.addAction(whois_user)
        menu.addAction(ignore_action)
        menu.addAction(unignore_action)
        menu.addAction(kick_action)
        menu.addAction(dcc_send_action)
        menu.addAction(dcc_chat_action)
        if self.pinned_client is None:  # The data window shows the client on screen, so a pop-out has no entry for it
            menu.addAction(open_user_data_action)

        # Show menu at cursor position
        menu.exec(self.mapToGlobal(pos))

    def dcc_send_file(self):
        """Pick a file and offer it to the selected user over DCC."""
        nickname = self.selected_nickname()
        if nickname:
            self.gui.start_dcc_send(nickname, self.irc_client)

    def dcc_chat(self):
        """Invite the selected user to a DCC chat."""
        nickname = self.selected_nickname()
        if nickname:
            spawn(self.irc_client.command_parser(f"/dcc chat {nickname}"), loop=self.irc_client.loop)

    def open_user_data_window(self):
        """Open the user data window for the selected user, once WHO data or a hostmask is known for them."""
        try:
            nickname = self.selected_nickname()
            if nickname and self.irc_client.user_details(nickname):
                self.gui.open_user_info(nickname, self.irc_client)
        except Exception as e:
            logging.error(f"Error Showing User Data: {e}")

    def open_dm_with_user(self):
        """Open a DM with the selected user."""
        item = self.currentItem()
        if not item:
            return
        client = self.irc_client
        if self.pinned_client is None:
            spawn(client.command_parser(f"/query {item.text()}"), loop=client.loop)
        else:  # From a pop-out or pane, whose server may not be the one on screen
            spawn(self.gui.open_query_from_pane(client, self.selected_nickname()), loop=client.loop)

    def whois_the_user(self):
        """Runs a whois command on the selected user."""
        user = self.selected_nickname()
        if user:
            window = None
            if self.pinned_client is not None:  # The reply is shown in the pop-out or pane that asked
                entry = self.gui.pop_out_windows.get((self.irc_client.server_name, self.pinned_channel))
                window = entry[1] if entry else None
            self.irc_client.note_whois_request(user, window)
            spawn(self.irc_client.cmd_whois(user), loop=self.irc_client.loop)

    def ignore_user(self):
        """Add the selected user to the ignore list."""
        user = self.selected_nickname()
        if user:
            spawn(self.irc_client.ignore_user_from_gui(user), loop=self.irc_client.loop)

    def unignore_user(self):
        """Remove the selected user from the ignore list."""
        user = self.selected_nickname()
        if user:
            spawn(self.irc_client.unignore_user_from_gui(user), loop=self.irc_client.loop)

    def kick_user_from_channel(self):
        """Kick the selected user from the list's channel with the message "Bye <3"."""
        user = self.selected_nickname()
        if user:
            spawn(self.irc_client.cmd_kick(["/kick", user, self.channel, "Bye <3"]), loop=self.irc_client.loop)
