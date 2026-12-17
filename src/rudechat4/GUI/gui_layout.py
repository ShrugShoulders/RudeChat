"""Building the main window: its size, widgets and keyboard shortcuts. Mixed into ``RudeGui``."""
import logging

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import QAbstractScrollArea, QLabel, QSizePolicy

from rudechat4.Components.rude_channel_list_widget import RudeChannelListWidget
from rudechat4.Components.rude_format_bar import RudeFormatBar
from rudechat4.Components.rude_input_filters import ArrowKeyEventFilter, TabEventFilter
from rudechat4.Components.rude_message_entry import RudeMessageEntry
from rudechat4.Components.rude_server_selector import RudeServerSelector
from rudechat4.Components.rude_text_browser import RudeTextBrowser
from rudechat4.Components.rude_topic_label import RudeTopicLabel
from rudechat4.Components.rude_user_list_widget import RudeUserListWidget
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

        self.gridLayout.addWidget(self.topic_label, 0, 0, 1, 2)

        self.chat_box = RudeTextBrowser(self)
        self.chat_box.setReadOnly(True)
        self.chat_box.channelClicked.connect(self.join_clicked_channel)
        self.topic_label.chantypes = lambda: self.irc_client.chantypes
        self.topic_label.channelClicked.connect(self.join_clicked_channel)
        self.chat_box.setAcceptRichText(True)

        self.gridLayout.addWidget(self.chat_box, 1, 0, 3, 2)

        self.id_label = QLabel(self, text="Nickname | #Channel ▶")
        self.id_label.setTextFormat(Qt.TextFormat.PlainText)  # The channel name comes from the network. It is never markup.

        self.gridLayout.addWidget(self.id_label, 4, 0, 1, 1)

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

        self.gridLayout.addWidget(self.text_field, 4, 1, 1, 1)
        self.format_bar = RudeFormatBar(self.text_field, self)
        self.gridLayout.addWidget(self.format_bar, 5, 1, 1, 1)

        self.user_selector_label = QLabel(self, text="Users (0)")
        self.user_selector_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        self.gridLayout.addWidget(self.user_selector_label, 0, 2, 1, 1)

        self.user_selector_list = RudeUserListWidget(self)
        self.tab_filter = TabEventFilter(
            self.text_field, self.user_selector_list,
            get_client=lambda: self.irc_client, get_terminator=lambda: self.tab_complete_terminator)
        self.text_field.installEventFilter(self.tab_filter)
        self.user_selector_list.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.user_selector_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
        self.user_selector_list.setItemAlignment(Qt.AlignmentFlag.AlignLeading)
        self.user_selector_list.setAutoFillBackground(True)

        self.gridLayout.addWidget(self.user_selector_list, 1, 2, 1, 1)

        # self.server_selector_label = QLabel(self, text="Servers")
        # self.server_selector_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        # self.server_selector_list = RudeServerListWidget(self)
        # self.server_selector_list.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        # self.server_selector_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
        # self.server_selector_list.itemClicked.connect(self.on_server_change)
        # self.server_selector_list.setItemAlignment(Qt.AlignmentFlag.AlignLeading)
        # self.server_selector_list.setAutoFillBackground(True)

        # self.gridLayout.addWidget(self.server_selector_list, 4, 2, 1, 1)

        self.server_selector_box = RudeServerSelector(self)
        self.server_selector_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.server_selector_box.currentIndexChanged.connect(self.on_server_change)
        self.server_selector_box.reselected.connect(lambda _index: self.on_server_change(None))

        self.gridLayout.addWidget(self.server_selector_box, 4, 2, 1, 1)

        self.channel_selector_label = QLabel(self, text="Channels (0)")
        self.channel_selector_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        self.gridLayout.addWidget(self.channel_selector_label, 2, 2, 1, 1)

        self.channel_selector_list = RudeChannelListWidget(self)
        self.channel_selector_list.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.channel_selector_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
        self.channel_selector_list.itemClicked.connect(self.on_channel_click)
        self.channel_selector_list.setAutoFillBackground(True)

        self.gridLayout.addWidget(self.channel_selector_list, 3, 2, 1, 1)
        self.gridLayout.setRowStretch(1, 1)
        self.gridLayout.setRowStretch(3, 1)

        self.create_tray_icon()
        self.set_shortcuts()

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
        }
        for option, action in actions.items():
            key = self.shortcut_keys.get(option, '')
            if key:
                self.window_shortcuts.append(QShortcut(QKeySequence(key), self, activated=action))

    def bind_return_key(self):
        loop = current_loop()
        self.text_field.returnPressed.connect(lambda: spawn(self.on_enter_key(), name="on_enter_key", loop=loop))
