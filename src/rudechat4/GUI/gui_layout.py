"""Building the main window: its size, widgets and keyboard shortcuts. Mixed into ``RudeGui``."""
import configparser
import logging

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QGridLayout, QLabel, QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)

from rudechat4.Components.rude_channel_list_widget import RudeChannelListWidget
from rudechat4.Components.rude_format_bar import RudeFormatBar
from rudechat4.Components.rude_input_filters import ArrowKeyEventFilter, TabEventFilter
from rudechat4.Components.rude_message_entry import RudeMessageEntry
from rudechat4.Components.rude_server_selector import RudeServerSelector
from rudechat4.Components.rude_server_tree import RudeServerTree
from rudechat4.Components.rude_splitter import RudeSplitter
from rudechat4.Components.rude_text_browser import RudeTextBrowser
from rudechat4.Components.rude_topic_label import RudeTopicLabel
from rudechat4.Components.rude_user_list_widget import RudeUserListWidget
from rudechat4.Util import config_store
from rudechat4.Util.background import spawn
from rudechat4.Util.event_loop import current_loop


class LayoutMixin:
    """Building the main window: its size, widgets and keyboard shortcuts."""

    def set_screen_size(self):
        try:
            screen = QGuiApplication.primaryScreen()
            if not screen:
                raise ValueError("No available screen detected.")  # Handle None case

            width = screen.size().width()
            height = screen.size().height()
            width = width // 2
            height = height // 2
            self.app_size = [width, height]
        except Exception as e:
            logging.error(f"Unable to get screen size: {e}. Using default variables.")

    def init_layout(self):

        self.topic_label = RudeTopicLabel("Topic: ", self)
        self.topic_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.topic_label.setWordWrap(True)

        # The chat and its entry row on the left, the lists on the right, with a divider that can be dragged
        chat_pane, side_pane, users_pane, channels_pane = QWidget(), QWidget(), QWidget(), QWidget()
        chat_layout, side_layout = QVBoxLayout(chat_pane), QVBoxLayout(side_pane)
        users_layout, channels_layout = QVBoxLayout(users_pane), QVBoxLayout(channels_pane)
        for layout in (chat_layout, side_layout, users_layout, channels_layout):
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(5)

        chat_layout.addWidget(self.topic_label)

        self.chat_box = RudeTextBrowser(self)
        self.chat_box.setReadOnly(True)
        self.chat_box.channelClicked.connect(self.join_clicked_channel)
        self.topic_label.chantypes = lambda: self.irc_client.chantypes
        self.topic_label.channelClicked.connect(self.join_clicked_channel)
        self.chat_box.setAcceptRichText(True)

        chat_layout.addWidget(self.chat_box, 1)

        self.id_label = QLabel(self, text="Nickname | #Channel ▶")
        self.id_label.setTextFormat(Qt.TextFormat.PlainText)  # The channel name comes from the network. It is never markup.

        entry_rows = QGridLayout()  # The formatting buttons line up under the entry, not under the label
        entry_rows.addWidget(self.id_label, 0, 0)
        chat_layout.addLayout(entry_rows)

        self.text_field = RudeMessageEntry(
            self, spell_enabled=self.spellcheck_enabled, spell_language=self.spellcheck_language,
            nick_provider=self.spellcheck_nicknames, format_shortcuts=self.shortcut_keys)
        self.text_field.setFrame(False)
        self.arrow_key_filter = ArrowKeyEventFilter(self.text_field, lambda: self.show_previous_entry(), lambda: self.show_next_entry())
        self.text_field.installEventFilter(self.arrow_key_filter)
        self.text_field.setPlaceholderText("Connecting... please wait...")
        self.text_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        # self.text_field.sizePolicy().setHorizontalStretch(0)
        # self.text_field.sizePolicy().setVerticalStretch(0)
        # self.text_field.sizePolicy().setHeightForWidth(self.text_field.sizePolicy().hasHeightForWidth())
        QTimer.singleShot(0, self.bind_return_key)

        entry_rows.addWidget(self.text_field, 0, 1)
        self.chat_box.plainClicked.connect(lambda: self.text_field.setFocus())
        self.format_bar = RudeFormatBar(self.text_field, self)
        entry_rows.addWidget(self.format_bar, 1, 1)

        # Who is typing, and the message a reply is to. Empty and hidden most of the time.
        self.status_label = QLabel(self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)   # Nicknames and message text come from the network
        self.status_label.setVisible(False)
        entry_rows.addWidget(self.status_label, 2, 1)
        self.text_field.textChanged.connect(self.on_entry_text_changed)
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(700)
        self.status_timer.timeout.connect(self.refresh_status_label)
        self.status_timer.start()
        self.chat_box.menu_hook = self.add_chat_menu_items

        self.user_selector_label = QLabel(self, text="Users (0)")
        self.user_selector_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        users_layout.addWidget(self.user_selector_label)

        self.user_selector_list = RudeUserListWidget(self, fixed_width=False)  # The divider sets its width
        self.tab_filter = TabEventFilter(
            self.text_field, self.user_selector_list,
            get_client=lambda: self.irc_client, get_terminator=lambda: self.tab_complete_terminator)
        self.text_field.installEventFilter(self.tab_filter)
        self.user_selector_list.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.user_selector_list.setItemAlignment(Qt.AlignmentFlag.AlignLeading)
        self.user_selector_list.setAutoFillBackground(True)

        users_layout.addWidget(self.user_selector_list)

        self.server_selector_box = RudeServerSelector(self)
        self.server_selector_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.server_selector_box.currentIndexChanged.connect(self.on_server_change)
        self.server_selector_box.reselected.connect(lambda _index: self.on_server_change(None))
        # A long server name must not stop the side pane being made narrow
        self.server_selector_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.server_selector_box.setMinimumContentsLength(4)

        self.channel_selector_label = QLabel(self, text="Channels (0)")
        self.channel_selector_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        channels_layout.addWidget(self.channel_selector_label)

        self.channel_selector_list = RudeChannelListWidget(self)
        self.channel_selector_list.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.channel_selector_list.itemClicked.connect(self.on_channel_click)
        self.channel_selector_list.setAutoFillBackground(True)

        channels_layout.addWidget(self.channel_selector_list)
        self.server_tree = RudeServerTree(self)  # Stands in for the list and the server drop-down when chosen
        channels_layout.addWidget(self.server_tree)

        self.lists_splitter = RudeSplitter(Qt.Orientation.Vertical, share=self.users_percent / 100)
        self.lists_splitter.addWidget(users_pane)
        self.lists_splitter.addWidget(channels_pane)
        side_layout.addWidget(self.lists_splitter, 1)
        side_layout.addWidget(self.server_selector_box)

        self.side_splitter = RudeSplitter(Qt.Orientation.Horizontal,
                                          pixels=self.side_width or self.user_selector_list.list_width())
        # The chat and any split panes (see ``open_split_pane``), side by side
        self.chat_columns = QSplitter(Qt.Orientation.Horizontal)
        self.chat_columns.setChildrenCollapsible(False)
        self.chat_columns.addWidget(chat_pane)
        self.side_splitter.addWidget(self.chat_columns)
        self.side_splitter.addWidget(side_pane)

        # Split, the channels and server drop-down have a pane of their own on the left
        left_pane = QWidget()
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(5)
        self.outer_splitter = RudeSplitter(Qt.Orientation.Horizontal,
                                           pixels=self.left_width or self.user_selector_list.list_width())
        self.outer_splitter.held = 0
        self.outer_splitter.addWidget(left_pane)
        self.outer_splitter.addWidget(self.side_splitter)
        self.gridLayout.addWidget(self.outer_splitter, 0, 0)

        self.chat_layout, self.channels_layout = chat_layout, channels_layout
        self.side_pane, self.side_layout = side_pane, side_layout
        self.left_pane, self.left_layout = left_pane, left_layout
        self.list_panes = {'users': users_pane, 'channels': channels_pane}
        self.apply_layout()
        self.watch_pane_sizes()
        QApplication.instance().focusChanged.connect(self.follow_focus)

        self.create_tray_icon()
        self.set_shortcuts()

    def apply_layout(self):
        """Arrange the window, and the pop-outs, as the layout settings say. Pane sizes are kept."""
        tabs = self.channel_list_place in ('above', 'below')
        tree = self.channel_list_place == 'tree'
        split = self.side_pane_place == 'split' and not tabs  # With tabs there is nothing to put on the left
        side = 0 if self.side_pane_place == 'left' else 1
        if self.side_splitter.indexOf(self.side_pane) != side:
            self.side_splitter.insertWidget(side, self.side_pane)  # Moves it: a splitter holds a widget once
        self.side_splitter.held = side

        channels = self.list_panes['channels']
        self.channel_selector_list.set_tabs(tabs)
        if tabs:
            # Taken out first, so the position is counted without it
            self.channels_layout.addWidget(self.channel_selector_list)
            below = self.channel_list_place == 'below'
            self.chat_layout.insertWidget(self.chat_layout.indexOf(self.chat_box) + below, self.channel_selector_list)
        elif self.channels_layout.indexOf(self.channel_selector_list) < 0:
            self.channels_layout.insertWidget(1, self.channel_selector_list)

        if split:
            self.left_layout.addWidget(channels, 1)  # Takes it out of wherever it was
            self.left_layout.addWidget(self.server_selector_box)
        else:
            first = self.list_panes['users' if tabs else self.top_list]
            if self.lists_splitter.indexOf(channels) < 0:
                self.lists_splitter.addWidget(channels)
            if self.lists_splitter.indexOf(first) != 0:
                self.lists_splitter.insertWidget(0, first)
            self.side_layout.addWidget(self.server_selector_box)
            self.lists_splitter.share = self.top_share(self.users_percent / 100)
        channels.setVisible(not tabs)  # With tabs the users have the whole height
        self.channel_selector_list.setVisible(not tree)
        self.server_selector_box.setVisible(not tree)
        self.server_tree.set_active(tree)
        if getattr(self, "irc_client", None) is not None and hasattr(self, "update_channel_label"):
            self.update_channel_label()

        self.left_pane.setVisible(split)
        self.side_pane.setVisible(self.side_pane_place != 'hidden')
        for splitter in (self.outer_splitter, self.side_splitter, self.lists_splitter):
            splitter.apply()

        self.topic_label.setVisible(self.show_topic)
        self.id_label.setVisible(self.show_nick_label)
        self.apply_menu_bar()
        for _window, ui in list(getattr(self, 'pop_out_windows', {}).values()):
            ui.apply_layout()

    def apply_menu_bar(self):
        """Hide the menu bar only where it is part of the window (not on macOS), and only while a shortcut still
        opens the settings, so there is a way to bring it back."""
        menu_bar = self.master.menuBar()
        if not menu_bar.isNativeMenuBar():
            menu_bar.setVisible(self.show_menu_bar or not self.shortcut_keys.get('open_gui_config'))

    def toggle_side_pane(self):
        """The shortcut: hide the lists, or bring them back where they were. The choice is saved."""
        if self.side_pane_place == 'hidden':
            self.side_pane_place = self.last_side_pane
        else:
            self.last_side_pane, self.side_pane_place = self.side_pane_place, 'hidden'
        self.apply_layout()
        try:
            config_store.set_app_option('Layout', 'side_pane', self.side_pane_place)
            config_store.set_app_option('Layout', 'last_side_pane', self.last_side_pane)
        except (OSError, ValueError, configparser.Error) as e:
            logging.error(f"Could not save the side pane setting: {e}")

    def top_share(self, users_share):
        """The users' part of the height as the top list's part, and the other way round: it is its own inverse."""
        return users_share if self.top_list == 'users' else 1 - users_share

    def watch_pane_sizes(self):
        """Save the dividers once a drag settles. Until the side one is dragged it follows the list font."""
        self.layout_save_timer = QTimer(self)
        self.layout_save_timer.setSingleShot(True)
        self.layout_save_timer.setInterval(500)
        self.layout_save_timer.timeout.connect(self.save_pane_sizes)
        self.side_splitter.dragged.connect(self.side_dragged)
        self.lists_splitter.dragged.connect(self.lists_dragged)
        self.outer_splitter.dragged.connect(self.left_dragged)
        self.user_selector_list.width_changed.connect(self.follow_list_font)
        QApplication.instance().aboutToQuit.connect(self.flush_pane_sizes)

    def side_dragged(self):
        self.side_width = self.side_splitter.pixels
        self.layout_save_timer.start()

    def left_dragged(self):
        self.left_width = self.outer_splitter.pixels
        self.layout_save_timer.start()

    def lists_dragged(self):
        self.users_percent = round(self.top_share(self.lists_splitter.share) * 100)
        self.layout_save_timer.start()

    def follow_list_font(self, width):
        for saved, splitter in ((self.side_width, self.side_splitter), (self.left_width, self.outer_splitter)):
            if not saved:
                splitter.pixels = width
                splitter.apply()

    def flush_pane_sizes(self):
        if self.layout_save_timer.isActive():
            self.layout_save_timer.stop()
            self.save_pane_sizes()

    def save_pane_sizes(self):
        try:
            for option in ('side_width', 'left_width', 'popout_width'):
                if getattr(self, option):
                    config_store.set_app_option('Layout', option, str(getattr(self, option)))
            config_store.set_app_option('Layout', 'users_percent', str(self.users_percent))
        except (OSError, ValueError, configparser.Error) as e:
            logging.error(f"Could not save the pane sizes: {e}")

    def set_shortcuts(self):
        """Register the window shortcuts from ``self.shortcut_keys``. Earlier ones are removed first, so this can run again after a change."""
        for shortcut in getattr(self, 'window_shortcuts', []):
            shortcut.setEnabled(False)
            shortcut.setParent(None)
            shortcut.deleteLater()
        self.window_shortcuts = []

        actions = {
            'next_channel': self.cycle_channel_selection_down,
            'next_channel_alt': self.cycle_channel_selection_down,
            'previous_channel': self.cycle_channel_selection_up,
            'previous_channel_alt': self.cycle_channel_selection_up,
            'next_server': self.cycle_server_selection,
            'open_gui_config': self.open_gui_config_window,
            'open_server_config': self.open_client_config_window,
            'toggle_format_bar': self.toggle_format_bar,
            'toggle_side_pane': self.toggle_side_pane,
        }
        for option, action in actions.items():
            key = self.shortcut_keys.get(option, '')
            if key:
                self.window_shortcuts.append(QShortcut(QKeySequence(key), self, activated=action))

    def bind_return_key(self):
        loop = current_loop()
        self.text_field.returnPressed.connect(lambda: spawn(self.on_enter_key(), name="on_enter_key", loop=loop))
