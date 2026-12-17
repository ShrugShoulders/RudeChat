#!/usr/bin/env python3
import asyncio
import configparser
import json
import logging
import os
import random
import time

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import (
    QAction, QColor, QGuiApplication, QIcon, QKeySequence, QShortcut, QTextCursor,
)
from PyQt6.QtWidgets import (
    QAbstractScrollArea, QApplication, QComboBox, QFileDialog, QGridLayout, QInputDialog, QLabel,
    QMenu, QMessageBox, QPushButton, QSizePolicy, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from rudechat4.Components.rude_channel_list_widget import RudeChannelListWidget
from rudechat4.Components.rude_format_bar import RudeFormatBar
from rudechat4.Components.rude_input_filters import ArrowKeyEventFilter, TabEventFilter
from rudechat4.Components.rude_message_entry import RudeMessageEntry
from rudechat4.Components.rude_server_selector import RudeServerSelector
from rudechat4.Components.rude_text_browser import RudeTextBrowser
from rudechat4.Components.rude_topic_label import RudeTopicLabel
from rudechat4.Components.rude_user_list_widget import RudeUserListWidget
from rudechat4.GUI.dcc_window import DccWindow
from rudechat4.GUI.list_window import ChannelListWindow
from rudechat4.GUI.rude_colours import RudeColours
from rudechat4.GUI.rude_config_gui import RudeConfigGui
from rudechat4.GUI.rude_config_server import RudeConfigServer
from rudechat4.GUI.rude_popout import RudePopout
from rudechat4.GUI.rude_shutdown import RudeShutdown
from rudechat4.GUI.user_data_display import RudeUserData
from rudechat4.GUI.window_theme import apply_window_theme
from rudechat4.Util.atomic_write import write_text_atomically_sync
from rudechat4.Util.background import spawn
from rudechat4.Util.config_values import checked_color, checked_font_size, set_ini_value
from rudechat4.Util.dcc import DccSettings
from rudechat4.Util.event_loop import current_loop
from rudechat4.Util.fonts import css_family, mono_font, usable_family
from rudechat4.Util.format_codes import shorthand_to_codes
from rudechat4.Util.nick_cleaner import clean_nicknames
from rudechat4.Util.rude_formatter import (
    RudeFormatter, escape_color_codes, notification_text, restyle_font,
)
from rudechat4.Util.rude_log_writer import flush_and_stop as flush_log_writer
from rudechat4.Util.rude_logger import configure_logging, enable_debug_logging
from rudechat4.Util.shortcuts import read_shortcuts
from rudechat4.Util.upload_check import upload_question
from rudechat4.global_variables import G_CONFIG_DIR, G_SOURCE_DIR, ICON_FILE, UPLOAD_URL
from rudechat4.rude_client import RudeChatClient

class BatchDecoderWorkerSignals(QObject):
    # Decoded runs for a group of messages, and the display generation they were started under
    decoded = pyqtSignal(list, int)

    # Signal batch completion
    finished = pyqtSignal()

    # The same, carrying the display generation, so the GUI thread knows which batch ended
    done = pyqtSignal(int)

class BatchDecoderWorker(QRunnable):
    """Decode messages off the GUI thread and hand the runs back in groups.

        Every worker runs on one shared single-thread pool, so groups reach the GUI in the order the
        messages were submitted. A group is inserted in one edit block, so ``CHUNK`` trades how often
        the window can repaint during a long batch against how much layout work is repeated.
    """
    CHUNK = 100

    def __init__(self, messages_input, decode_func, generation):
        super().__init__()

        # Unify the input: wrap a single string in a list
        if isinstance(messages_input, str):
            self.messages_list = [messages_input]
        elif isinstance(messages_input, list):
            self.messages_list = messages_input
        else:
            self.messages_list = []

        self.decode_func = decode_func
        self.generation = generation
        self.signals = BatchDecoderWorkerSignals()

    def run(self):
        """Decode all messages in order and emit ``decoded`` once per CHUNK messages."""
        pending = []
        for count, message in enumerate(self.messages_list, 1):
            try:
                pending.extend(self.decode_func(message))
            except Exception as e:
                logging.error(f"BatchDecoderWorker error: {e} for message: {message}...")
            if count % self.CHUNK == 0 and pending:
                self.signals.decoded.emit(pending, self.generation)
                pending = []
        if pending:
            self.signals.decoded.emit(pending, self.generation)

        self.signals.finished.emit()
        self.signals.done.emit(self.generation)

class RudeGui(QWidget):
    # Initialisation and Setup
    def __init__(self, master):
        super().__init__()
        self.master = master
        self.app_size = [800, 600]
        self.set_screen_size()
        self.master.resize(self.app_size[0], self.app_size[1])
        self.gridLayout = QGridLayout(self)
        self.gridLayout.setSpacing(5)

        self.read_config()
        self.formatter = RudeFormatter(self)  # Reads this window's fonts and colours each time it formats
        self.decode_pool = QThreadPool(self)  # One thread, so decoded text arrives in the order it was sent
        self.decode_pool.setMaxThreadCount(1)
        self.display_generation = 0
        self.pinned_generation = None  # While a channel's history is being added, keep the view at the bottom
        # Nickname colour saves are batched: callers mark the files dirty and one timer writes them.
        self.colors_dirty = False
        self.colors_bak_rewrite = False
        self.colors_bak_check = False
        self.colors_save_timer = QTimer(self)
        self.colors_save_timer.setSingleShot(True)
        self.colors_save_timer.setInterval(2000)
        self.colors_save_timer.timeout.connect(self.flush_nickname_colors)

        # Initialise layout
        self.init_layout()

        # Initialise other instance variables
        self.set_misc_variables()

        # Set GUI Theme
        self.set_gui_theme()
        self.apply_format_settings()

        # Initialise client
        self.init_client()

        self.master.chat_upload_file_action.triggered.connect(self.start_upload)
        self.master.dcc_transfers_action.triggered.connect(self.show_dcc_window)
        self.master.dcc_send_file_action.triggered.connect(lambda _checked=False: self.start_dcc_send())
        self.master.chat_clear_chat_action.triggered.connect(self.clear_chat_window)
        self.master.chat_reload_macros_action.triggered.connect(self.reload_macros)
        self.master.colors_color_selector_action.triggered.connect(self.open_color_selector)
        self.master.colors_format_bar_action.toggled.connect(self.set_format_bar)
        self.master.colors_save_colors_action.triggered.connect(self.save_nickname_colors)
        self.master.colors_reset_colors_action.triggered.connect(self.reset_nick_colors)
        self.master.config_edit_servers_action.triggered.connect(self.open_client_config_window)
        self.master.config_edit_gui_action.triggered.connect(self.open_gui_config_window)
        configure_logging()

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

    def read_config(self):
        config_file = os.path.join(G_CONFIG_DIR, 'gui_config.ini')

        config = configparser.ConfigParser(interpolation=None)
        if os.path.exists(config_file):
            try:
                config.read(config_file, encoding="utf-8")
            except (configparser.Error, UnicodeDecodeError, OSError) as e:
                # A half-read file would give a mix of its values and the defaults. Use the defaults.
                logging.error(f"Could not read {config_file}: {e}. Using the default settings.")
                config = configparser.ConfigParser(interpolation=None)

        # A missing file, section or key gives the default. A colour or font size
        # Qt can't use is logged and replaced by its default.
        def color(section, option, default):
            return checked_color(config.get(section, option, fallback=default), default, option)

        def flag(section, option, default):
            try:
                return config.getboolean(section, option, fallback=default)
            except ValueError:
                logging.warning(f"Invalid yes/no value for '{option}': {config.get(section, option, fallback='')!r}. Using {default}.")
                return default

        def size(section, option, default=12):
            return checked_font_size(config.get(section, option, fallback=default), default, option)

        self.window_bg = color('Chat', 'window_bg', '#1b1e20')
        self.window_fg = color('Chat', 'window_fg', '#C0FFEE')
        self.window_font_family = usable_family(config.get('Chat', 'window_font_family', fallback='Hack'))
        self.window_font_size = size('Chat', 'window_font_size')
        self.chat_bg = color('Chat', 'chat_bg', '#1b1e20')
        self.chat_fg = color('Chat', 'chat_fg', '#C0FFEE')
        self.chat_font_family = usable_family(config.get('Chat', 'chat_font_family', fallback='Hack'))
        self.chat_font_size = size('Chat', 'chat_font_size')
        self.entry_bg = color('Entry', 'entry_bg', '#1b1e20')
        self.entry_fg = color('Entry', 'entry_fg', '#C0FFEE')
        self.entry_selected_bg = color('Entry', 'entry_selected_bg', '#C0FFEE')
        self.entry_font_family = usable_family(config.get('Entry', 'entry_font_family', fallback='Hack'))
        self.entry_font_size = size('Entry', 'entry_font_size')
        self.spellcheck_enabled = flag('Entry', 'spellcheck', True)
        self.spellcheck_language = config.get('Entry', 'spellcheck_language', fallback='en').strip().lower() or 'en'
        self.format_bar_enabled = flag('Entry', 'format_bar', False)
        self.format_preview_enabled = flag('Entry', 'format_preview', True)
        self.format_shorthand_enabled = flag('Entry', 'format_shorthand', False)
        self.emoji_autocomplete_enabled = flag('Entry', 'emoji_autocomplete', True)
        self.list_bg = color('Lists', 'list_bg', '#1b1e20')
        self.list_server_fg = color('Lists', 'list_server_fg', '#C0FFEE')
        self.list_channel_fg = color('Lists', 'list_channel_fg', '#C0FFEE')
        self.list_font_family = usable_family(config.get('Lists', 'list_font_family', fallback='Hack'))
        self.list_font_size = size('Lists', 'list_font_size')
        self.list_channel_current_bg = color('Lists', 'list_channel_current_bg', 'blue')
        self.list_channel_select_bg = color('Lists', 'list_channel_select_bg', 'blue')
        self.list_channel_needwho_fg = color('Lists', 'list_channel_needwho_fg', '#a4a4a4')
        self.list_user_fg = color('Lists', 'list_user_fg', '#C0FFEE')
        self.list_user_away_fg = color('Lists', 'list_user_away_fg', '#4c6c3b')
        self.main_nickname_color = color('Utility', 'main_nickname_color', '#39ff14')
        self.generate_nickname_colors = flag('Utility', 'generate_nickname_colors', True)
        self.minimize_to_tray = flag('Utility', 'minimize_to_tray', True)
        self.log_on = flag('Utility', 'turn_logging_on', False)
        if self.log_on:
            enable_debug_logging()
        self.tab_complete_terminator = config.get('Utility', 'tab_complete_terminator', fallback=':')
        self.scrollbar_bg = color('Utility', 'scrollbar_bg', '#2a2e32')
        self.url_color = color('Utility', 'url_color', '#3d85c6')
        self.shortcut_keys = read_shortcuts(config)
        self.dcc_settings = DccSettings.from_config(config)

    def spellcheck_nicknames(self):
        """Return the nicknames in the user list, without mode prefixes, so spell check skips them."""
        try:
            prefixes = ''.join(self.irc_client.mode_values)
        except AttributeError:
            prefixes = '~&@%+!.'
        return [self.user_selector_list.item(i).text().lstrip(prefixes)
                for i in range(self.user_selector_list.count())]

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

    def cycle_channel_selection_up(self):
        count = self.channel_selector_list.count()
        if count == 0:
            return 

        current_index = -1
        current_channel = self.irc_client.current_channel

        if current_channel:
            for i in range(count):
                item = self.channel_selector_list.item(i)
                if item.text() == current_channel:
                    current_index = i
                    break

        # Move to previous index
        previous_index = (current_index - 1 + count) % count

        self.channel_selector_list.scrollToItem(self.channel_selector_list.item(previous_index))

        # Simulate a click on previous item
        self.the_force_click(previous_index)

    def cycle_channel_selection_down(self):
        count = self.channel_selector_list.count()
        if count == 0:
            return 

        current_index = -1
        current_channel = self.irc_client.current_channel

        if current_channel:
            for i in range(count):
                item = self.channel_selector_list.item(i)
                if item.text() == current_channel:
                    current_index = i
                    break

        # Move to next index
        next_index = (current_index + 1) % count

        self.channel_selector_list.scrollToItem(self.channel_selector_list.item(next_index))

        # Simulate a click on next item
        self.the_force_click(next_index)

    def cycle_server_selection(self):
        count = self.server_selector_box.count()
        if count == 0:
            return

        current_index = self.server_selector_box.currentIndex()

        # Move to next index
        next_index = (current_index + 1) % count

        # Select and scroll to next item
        self.server_selector_box.setCurrentIndex(next_index)

        self.on_server_change(None)

    def select_first_server(self):
        server_count = self.server_selector_box.count()
        index_server = 0

        if server_count > 0:
            self.server_selector_box.setCurrentIndex(index_server)

            self.on_server_change(None)
            return

    def set_gui_theme(self):  # Apply GUI theme settings
        # Set Chat Font
        chat_font = mono_font(self.chat_font_family, self.chat_font_size)
        self.chat_box.setFont(chat_font)

        # Apply Topic Label Theme
        self.topic_label.setStyleSheet(f"""
            color: {self.window_fg};
            background-color: {self.window_bg};
            font-family: {css_family(self.window_font_family)};
            font-size: {self.window_font_size}px;
        """)

        self.master.setStyleSheet(f"""
            color: {self.window_fg};
            background-color: {self.window_bg};
        """)

        # Apply Chat Box Theme
        self.chat_box.setStyleSheet(f"""
            color: {self.chat_fg};
            background-color: {self.chat_bg};
            font-family: {css_family(self.chat_font_family)};
            font-size: {self.chat_font_size}px;
        """)

        # Apply Input Field Theme
        self.text_field.setStyleSheet(f"""
            color: {self.entry_fg};
            background-color: {self.entry_bg};
            selection-background-color: {self.entry_selected_bg};
            font-family: {css_family(self.entry_font_family)};
            font-size: {self.entry_font_size}px;
        """)

        # Apply User List Theme
        self.user_selector_list.setStyleSheet(f"""
            color: {self.list_user_fg};
            background-color: {self.list_bg};
            font-family: {css_family(self.list_font_family)};
            font-size: {self.list_font_size}px;
        """)

        # Apply Server List Theme
        # self.server_selector_list.setStyleSheet(f"""
        #     color: {self.list_server_fg};
        #     background-color: {self.list_bg};
        #     font-family: {css_family(self.list_font_family)};
        #     font-size: {self.list_font_size}px;
        # """)

        # Apply Channel List Theme
        self.channel_selector_list.setStyleSheet(f"""
            color: {self.list_channel_fg};
            background-color: {self.list_bg};
            font-family: {css_family(self.list_font_family)};
            font-size: {self.list_font_size}px;
        """)

        # Apply Scrollbar Theme
        self.setStyleSheet(f"""
            QScrollBar:vertical {{
                border: none;
                background: {self.scrollbar_bg };
                width: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:vertical {{
                background: {self.scrollbar_bg };
                min-height: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: none;
                border: none;
            }}

            QScrollBar:horizontal {{
                border: none;
                background: {self.scrollbar_bg };
                height: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:horizontal {{
                background: {self.scrollbar_bg };
                min-width: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                background: none;
                border: none;
            }}

        """)

        # Apply Labels (User, Server, and Channel Sections)
        label_font = f"font-family: {css_family(self.window_font_family)}; font-size: {self.window_font_size}px;"
        self.user_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")
        # self.server_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")
        self.channel_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")

        # Apply Message ID Label Theme
        self.id_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")

        # Apply Topic Label Theme. This replaces the style sheet set above, so the font is repeated here.
        self.topic_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")
        self.topic_label.set_link_color(self.url_color)

        # Apply Selection Colors
        # self.server_selector_list.setStyleSheet(self.server_selector_list.styleSheet() + f"selection-background-color: {self.list_channel_current_bg};")
        self.channel_selector_list.setStyleSheet(self.channel_selector_list.styleSheet() + f"selection-background-color: {self.list_channel_current_bg};")
        self.highlight_who_channels()
        self.apply_window_themes()

    # The separate windows that are kept: the DCC transfers window and the two settings windows.
    THEMED_WINDOWS = ("dcc_window", "server_settings_window", "gui_settings_window")

    def apply_window_themes(self):
        """Give the windows that exist the current colours and font. Called whenever the theme is applied."""
        for name in self.THEMED_WINDOWS:
            window = getattr(self, name, None)
            if window is not None:
                apply_window_theme(window, self)

    def set_misc_variables(self):
        self.nickname_colors = self.load_nickname_colors()
        self.clients = {}
        self.shutting_down = False  # True once a quit has started, so it runs only once
        self.startup_connects = set()  # background connect tasks started at launch
        self.save_locks = {}  # server name -> asyncio.Lock that guards its channel_messages file
        self.skipped_configs = {}  # config path -> file mtime, for files that failed to load or were skipped as duplicates
        self.channel_topics = {}
        self.entry_history = []
        self.popped_out_channels = {}
        self.pop_out_windows = {}
        self.server_colors = {}
        self.download_channel_list = {} 
        self.history_index = 0
        self.previous_server_index = None
        self.iconed = False
        self.rude_shutdown = RudeShutdown(self)

    def save_lock(self, server_name):
        """Return the lock that serialises saves of one server's history file."""
        return self.save_locks.setdefault(server_name, asyncio.Lock())

    def init_client(self):
        self.irc_client = RudeChatClient(self.chat_box, self.text_field, self.master, self)
        self.apply_settings()
        self.show_startup_art()

    def apply_settings(self):
        self.highlight_away_users()
        self.set_gui_theme()
        self.apply_font_change()
        self.apply_format_settings()
        self.load_nickname_colors()
        self.reset_nick_colors()
        self.apply_spellcheck_settings()
        self.set_shortcuts()
        self.apply_format_shortcuts()

    def apply_font_change(self):
        """Make a new font take effect now. The style sheets restyle the widgets, but the text already in the
        chat view and in the pop-outs was drawn with the old font, so it is restyled here."""
        try:
            restyle_font(self.chat_box, self.chat_font_family, self.chat_font_size)
        except Exception as e:
            logging.error(f"Error applying the font change to the chat view: {e}")
        for window, ui in list(self.pop_out_windows.values()):
            try:
                ui.apply_font_change()
            except Exception as e:  # A window that is closing must not keep the others from changing.
                logging.error(f"Error applying the font change to a pop-out: {e}")

    def apply_format_settings(self):
        """Push the formatting bar and preview options, and the entry colours the preview needs, to the main entry
        and every open pop-out."""
        entries = [self.text_field]
        entries += [ui.input for _, ui in self.pop_out_windows.values() if hasattr(ui, 'input')]
        for entry in entries:
            entry.set_preview_enabled(self.format_preview_enabled)
            entry.set_emoji_suggestions(self.emoji_autocomplete_enabled)
            entry.set_preview_colors(self.entry_fg, self.entry_bg)
            if entry.format_bar is not None:
                entry.format_bar.setVisible(self.format_bar_enabled)
        action = getattr(self.master, 'colors_format_bar_action', None)
        if action is not None and action.isChecked() != self.format_bar_enabled:
            action.blockSignals(True)  # Only the check mark changes. set_format_bar already ran, or the file did.
            action.setChecked(self.format_bar_enabled)
            action.blockSignals(False)

    def toggle_format_bar(self):
        """The shortcut: show the formatting buttons if hidden, hide them if shown."""
        self.set_format_bar(not self.format_bar_enabled)

    def set_format_bar(self, visible):
        """Show or hide the formatting buttons now, and remember the choice in ``gui_config.ini``."""
        visible = bool(visible)
        self.format_bar_enabled = visible
        self.apply_format_settings()
        path = os.path.join(G_CONFIG_DIR, 'gui_config.ini')
        try:
            try:
                with open(path, encoding='utf-8', newline='') as handle:
                    text = handle.read()
            except FileNotFoundError:
                text = ''
            write_text_atomically_sync(path, set_ini_value(text, 'Entry', 'format_bar', 'true' if visible else 'false'))
        except (OSError, UnicodeError) as e:
            logging.error(f"Could not save the formatting buttons setting: {e}")

    def apply_format_shortcuts(self):
        """Push the formatting shortcuts to the main entry and every open pop-out."""
        entries = [self.text_field]
        entries += [ui.input for _, ui in self.pop_out_windows.values() if hasattr(ui, 'input')]
        for entry in entries:
            entry.set_format_shortcuts(self.shortcut_keys)
        for _, ui in self.pop_out_windows.values():
            if hasattr(ui, 'set_bar_shortcut'):
                ui.set_bar_shortcut(self.shortcut_keys.get('toggle_format_bar', ''))

    def apply_spellcheck_settings(self):
        """Push the spell check options to the main entry and every open pop-out."""
        entries = [self.text_field]
        entries += [ui.input for _, ui in self.pop_out_windows.values() if hasattr(ui, 'input')]
        for entry in entries:
            entry.spell.set_language(self.spellcheck_language)
            entry.set_spell_enabled(self.spellcheck_enabled)

    def bind_return_key(self):
        loop = current_loop()
        self.text_field.returnPressed.connect(lambda: spawn(self.on_enter_key(), name="on_enter_key", loop=loop))

    def get_channel_selector_items(self) -> list[str]:
        return [self.channel_selector_list.item(i).text() for i in range(self.channel_selector_list.count())]

    def show_previous_entry(self):
        if self.history_index > 0:
            self.history_index -= 1
            self.text_field.setText(self.entry_history[self.history_index])

    def show_next_entry(self):
        if self.history_index < len(self.entry_history) - 1:
            self.history_index += 1
            self.text_field.setText(self.entry_history[self.history_index])
        elif self.history_index == len(self.entry_history) - 1:
            self.history_index += 1
            self.text_field.clear()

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

    # Client Management
    @staticmethod
    def same_path(first, second):
        """True when two paths point at the same file."""
        return bool(first) and bool(second) and os.path.abspath(first) == os.path.abspath(second)

    def server_checker(self, server):
        """True when the config file named ``<server>.rudeserver`` is already loaded by a client.

        The file is matched by its path, not by the ``server_name`` inside it, so a file whose name
        differs from its ``server_name`` is still recognised. With no such file on disk, the name is
        compared with the loaded server names instead.
        """
        name = server.lower().split(" ")[0]
        config_path = self.find_config_file(name)
        if config_path:
            return any(self.same_path(getattr(client, "config", None), config_path) for client in self.clients.values())
        return any(key.lower() == name for key in self.clients)

    def add_client(self, server_name, irc_client):
        """Register a client under its server name. Returns False, and changes nothing, if the name is taken.

        Names are compared without regard to case. A second client is never allowed to replace a
        loaded one, because the replaced client would keep its connection and tasks with nothing
        left that could reach it.
        """
        if any(key.lower() == server_name.lower() for key in self.clients):
            return False

        # Store the IRC client instance.
        self.clients[server_name] = irc_client

        # Get the current list of unique server names from the clients dictionary keys.
        unique_server_names = list(self.clients.keys())
        
        # Clear the existing items in the QComboBox.
        self.server_selector_box.clear()

        # Add the unique server names to the QComboBox.
        for server in unique_server_names:
            self.server_selector_box.addItem(server)

        # Find the index of the newly added server name
        index = self.server_selector_box.findText(server_name)
        if index != -1:
            self.server_selector_box.setCurrentIndex(index)
        
        self.select_first_server()
        return True

    @staticmethod
    def peek_server_name(config_file):
        """The ``server_name`` in a file, or None if it has none or can't be read. Changes nothing."""
        try:
            return RudeChatClient._load_config(config_file).get('IRC', 'server_name', fallback=None)
        except Exception:
            return None

    def note_unloaded(self, config_file):
        """Remember a file that was not loaded, so it isn't retried until it changes."""
        try:
            self.skipped_configs[os.path.abspath(config_file)] = os.path.getmtime(config_file)
        except OSError:
            pass

    def unchanged_since_skip(self, config_file):
        """True when the file was not loaded earlier and hasn't been edited since."""
        try:
            return self.skipped_configs.get(os.path.abspath(config_file)) == os.path.getmtime(config_file)
        except OSError:
            return False

    async def discard_client(self, irc_client):
        """Stop a client that was never added, or is being dropped: cancel every task and close its socket."""
        irc_client.loop_running = False
        for task in list(irc_client.tasks.values()):
            task.cancel()
        await irc_client.shutdown_connection()

    async def init_client_with_config(self, config_file, fallback_server_name, wait=True):
        """Create a client from a config file, add it to the GUI and connect it if auto-connect is on.

        With ``wait=False`` the connect runs in the background, so the caller can add the next
        server straight away instead of waiting for this one's connect to finish or time out.
        """
        # Refuse a file whose server name is already loaded, before building anything.
        # Two clients with one name would collide, and the second would replace the first.
        file_name = os.path.basename(config_file)
        wanted_name = self.peek_server_name(config_file) or fallback_server_name
        existing_key, existing = self.find_client(wanted_name.lower(), config_file)
        if existing is not None:
            existing_file = getattr(existing, "config", None)
            if self.same_path(existing_file, config_file):
                self.insert_text_widget(f"'{file_name}' is already loaded.\n")
            else:
                self.note_unloaded(config_file)
                self.insert_text_widget(
                    f"Skipped '{file_name}': a server named '{existing_key}' is already loaded"
                    f"{' from ' + repr(os.path.basename(existing_file)) if existing_file else ''}. "
                    f"Give each .rudeserver file its own server_name.\n")
            return

        irc_client = None
        try:
            irc_client = RudeChatClient(self.chat_box, self.text_field, self.master, self)
            if self.log_on:
                logging.info(f"initializing client {irc_client} in progress")
            irc_client.tasks = {}  # Create a dictionary to store references to tasks
        except Exception as e:
            logging.error(f"Error initializing IRC client: {e}")
            return  # Stop further execution if client initialization fails

        try:
            irc_client.tasks["load_ascii_art_macros"] = spawn(irc_client.load_ascii_art_macros(), name="load_ascii_art_macros_task")
            if self.log_on:
                logging.info(f"Created ASCII art task")
        except Exception as e:
            logging.error(f"Error loading ASCII art macros: {e}")

        try:
            await irc_client.read_config(config_file)
        except Exception as e:
            # Don't add a half-configured client: it would have no config and no watcher.
            logging.error(f"Error reading configuration from {config_file}: {e}")
            await self.discard_client(irc_client)
            self.note_unloaded(config_file)
            self.insert_text_widget(
                f"Could not load '{os.path.basename(config_file)}': {e}\n"
                f"The server was not added. Fix the file, then use /connect {fallback_server_name}.\n")
            return

        # Use the server_name from config, otherwise fallback
        server_name = irc_client.server_name or fallback_server_name
        try:
            added = self.add_client(server_name, irc_client)
        except Exception as e:
            logging.error(f"Error adding client {server_name}: {e}")
            await self.discard_client(irc_client)
            self.note_unloaded(config_file)
            self.insert_text_widget(f"Could not add the server '{server_name}': {e}\n")
            return
        if not added:
            # Another file claimed this name while this one was loading.
            await self.discard_client(irc_client)
            self.note_unloaded(config_file)
            self.insert_text_widget(f"Skipped '{file_name}': a server named '{server_name}' is already loaded.\n")
            return
        self.skipped_configs.pop(os.path.abspath(config_file), None)

        if not irc_client.auto_connect_to_networks:
            return

        if wait:
            await self.create_tasks(irc_client, config_file)
        else:
            task = asyncio.create_task(self.create_tasks(irc_client, config_file), name=f"startup_connect_{irc_client.server_name}")
            self.startup_connects.add(task)  # keep a reference so the task isn't garbage collected
            task.add_done_callback(self.startup_connects.discard)
            return

        if self.log_on:
            logging.info("Finished Creating Client Tasks.")
            logging.info("Client initializing completed.")

    async def create_tasks(self, irc_client, config_file):
        """Connect one client and start its loops. Only one attempt per client may run at a time."""
        if irc_client.connecting:
            irc_client.add_server_message("Already connecting to this server, please wait.\n")
            return False
        irc_client.connecting = True
        try:
            return await self._create_tasks(irc_client, config_file)
        finally:
            irc_client.connecting = False

    async def _create_tasks(self, irc_client, config_file):
        # Make sure no loops from an earlier connection are still alive for this client.
        await irc_client.cancel_client_tasks()
        irc_client.disconnect_requested = False
        irc_client.loop_running = True

        try:
            await irc_client.connect(config_file)
            irc_client.is_connected = True
        except Exception as e:
            logging.error(f"Error connecting with configuration {config_file}: {e}")
            irc_client.is_connected = False
            irc_client.loop_running = False
            await irc_client.close_connection()
            irc_client.add_server_message(f"Connection failed: {e}\n")
            return False

        try:
            # Create and store references to tasks
            irc_client.tasks["keep_alive"] = spawn(irc_client.keep_alive(config_file), name="keep_alive_task")
        except Exception as e:
            logging.error(f"Error starting keep_alive task: {e}")

        try:
            irc_client.tasks["auto_save"] = spawn(irc_client.auto_save(), name="auto_save_task")
        except Exception as e:
            logging.error(f"Error starting auto_save task: {e}")

        try:
            irc_client.tasks["auto_trim"] = spawn(irc_client.auto_trim(), name="auto_trim_task")
        except Exception as e:
            logging.error(f"Error starting auto_trim task: {e}")

        try:
            irc_client.tasks["handle_incoming_message"] = spawn(irc_client.handle_incoming_message(config_file), name="handle_incoming_message_task")
        except Exception as e:
            logging.error(f"Error starting handle_incoming_message task: {e}")

        try:
            irc_client.tasks["auto_who"] = spawn(irc_client.request_who_for_all_channels(), name="auto_who_task")
        except Exception as e:
            logging.error(f"Error starting auto_who task: {e}")

        try:
            irc_client.tasks["auto_away"] = spawn(irc_client.away_watcher(), name="auto_away_task")
        except Exception as e:
            logging.error(f"Error starting auto_away task: {e}")

        try:
            irc_client.tasks["auto_clean"] = spawn(irc_client.the_cleaner(), name="auto_clean")
        except Exception as e:
            logging.error(f"Error starting auto_clean task: {e}")

        try:
            irc_client.tasks["away_update"] = spawn(irc_client.away_updater(), name="away_update")
        except Exception as e:
            logging.error(f"Error starting away_updater task: {e}")

        try:
            irc_client.tasks["el_worker"] = spawn(irc_client.the_worker(), name="la_worker")
        except Exception as e:
            logging.error(f"Error starting the_worker task: {e}") #thread_killer

        try:
            irc_client.tasks["who_missing_users"] = spawn(irc_client.request_who_for_missing_users(), name="who_missing")
        except Exception as e:
            logging.error(f"Error starting request_who_for_missing_users task: {e}")

        try:
            irc_client.tasks["thread_killer"] = spawn(irc_client.thread_killer(), name="thread_killer")
        except Exception as e:
            logging.error(f"Error starting thread_killer task: {e}")

        if self.log_on:
            logging.info("Finished Creating Client Tasks.")
            logging.info("Client initializing completed.")
        return True

    def find_config_file(self, name):
        """Case-insensitive lookup of <name>.rudeserver in the config directory."""
        try:
            files = sorted(os.listdir(G_CONFIG_DIR))
        except OSError:
            return None
        wanted = f"{name}.rudeserver"
        for file_name in files:
            if file_name.lower() == wanted:
                return os.path.join(G_CONFIG_DIR, file_name)
        return None

    def find_client(self, name, config_path=None):
        """Find a client by the config file it was loaded from, otherwise by server name.

        ``name`` must be lower case. The file match comes first, so a file is never matched to a
        different file's client just because the names agree.
        """
        if config_path:
            for key, client in self.clients.items():
                if self.same_path(getattr(client, "config", None), config_path):
                    return key, client
        for key, client in self.clients.items():
            if key.lower() == name:
                return key, client
        return None, None

    async def client_connect(self, server_name):
        try:
            name = server_name.strip().lower().split(" ")[0]
            config_path = self.find_config_file(name)
            key, client = self.find_client(name, config_path)

            if client is None:
                if not config_path:
                    self.insert_text_widget(f"No server or config file named '{name}' was found.\n")
                    return
                # The config file exists but was never loaded (for example it was added after startup).
                stem = os.path.splitext(os.path.basename(config_path))[0]
                await self.init_client_with_config(config_path, stem)
                key, client = self.find_client(stem.lower(), config_path)
                if client is None:
                    self.insert_text_widget(f"Could not load the config file for '{name}'.\n")
                    return
                if client.is_connected:
                    self.find_and_select_server(key)
                    return

            elif client.is_connected:
                self.insert_text_widget(f"Client '{key}' is already connected.\n")
                return

            # Prefer the path the client was loaded from, otherwise the file found by name.
            client_config = getattr(client, "config", None)
            path = client_config if client_config and os.path.exists(client_config) else config_path
            if not path:
                self.insert_text_widget(f"Config file '{name}.rudeserver' was not found for '{key}'.\n")
                logging.warning(f"Configuration file for '{key}' not found.")
                return

            if await self.create_tasks(client, path):
                self.find_and_select_server(key)

        except Exception as e:
            logging.error(f"Error in client_connect for server '{server_name}': {e}")
            self.insert_text_widget(f"Could not connect to '{server_name}': {e}\n")

    def find_and_select_server(self, server_name):
        """
        Finds an item in the server selection list with the given name and selects it.

        Args:
            server_name (str): The name of the server to find and select.
        """
        wanted = server_name.strip().lower().split(" ")[0]
        for index in range(self.server_selector_box.count()):
            # Entries can carry a ping suffix, such as "name - 23ms".
            entry = self.server_selector_box.itemText(index).split(" ")[0].lower()
            if entry == wanted:
                if self.server_selector_box.currentIndex() == index:
                    # No index change means no signal, so refresh the view directly.
                    self.on_server_change(None)
                else:
                    self.server_selector_box.setCurrentIndex(index)  # Fires on_server_change.
                return
        logging.error(f"Server '{server_name}' not found in the list.")

    def update_server_ping(self, server_name, ping_time=None):
        """Set or clear the ping suffix on one server's entry in the server list.

        ``ping_time`` is the text to show, such as ``23ms``, or None to clear it. The entry is
        matched on its whole name, ignoring case, so ``Lib`` never matches ``Libera``. The entry
        keeps its own spelling of the name, because ``on_server_change`` looks the client up by it.
        """
        wanted = server_name.strip().lower()
        for index in range(self.server_selector_box.count()):
            entry_name = self.server_selector_box.itemText(index).split(" ")[0]
            if entry_name.lower() == wanted:
                if ping_time is not None:
                    self.server_selector_box.setItemText(index, f"{entry_name} - {ping_time}")
                else:
                    self.server_selector_box.setItemText(index, entry_name)
                return

    def send_away_to_clients(self, away_message=None):
        if self.log_on:
            logging.info("Attempting AWAY with message")

        try:
            for server_name, irc_client in self.clients.items():
                # Assign the client reference
                client = irc_client

                if self.log_on:
                    logging.info(f"Client {client} AWAY attempt")

                loop = client.loop

                if self.log_on:
                    logging.info(f"Current Loop: {loop}")

                spawn(client.send_away_notification(away_message), name="away_client_task", loop=loop)

                if self.log_on:
                    logging.info(f"Sending AWAY to client: {client}")
                    logging.info(f"AWAY Message: {away_message}")

        except Exception as e:
            logging.error(f"Error in send_away_to_clients: {e}")

    def client_shutdown(self, quit_message=None):
        """Quit every server, save the chat history and close the app.

        This can be called from inside a coroutine, where the event loop is already running, so
        the work starts from the Qt event loop on the next turn instead of right here.
        """
        if self.shutting_down:
            return
        self.shutting_down = True
        self.minimize_to_tray = False
        QTimer.singleShot(0, lambda: self.run_shutdown(quit_message))

    def run_shutdown(self, quit_message):
        if self.log_on:
            logging.info("Attempting Client Shutdown.")

        # Show shutdown window
        self.rude_shutdown = RudeShutdown(self)
        self.rude_shutdown.show()
        self.rude_shutdown.setFocus()
        self.rude_shutdown.raise_()
        self.rude_shutdown.activateWindow()
        QApplication.processEvents()

        clients = [client for client in self.clients.values() if client]
        if clients:
            # The loop is only stepped by the 100 ms Qt timer, so every await would cost a tick.
            # Stepping it here without the wait finishes the whole shutdown in milliseconds.
            # (run_until_complete can't be used: the timer leaves a stop request pending on the loop.)
            loop = clients[0].loop
            task = loop.create_task(asyncio.wait_for(self.shutdown_clients(clients, quit_message), timeout=10))
            give_up = time.time() + 12
            try:
                while not task.done() and time.time() < give_up:
                    if not loop.is_running():  # Already running means a nested Qt loop is open: just pump events.
                        loop.stop()
                        loop.run_forever()  # one pass over the ready callbacks
                    QApplication.processEvents()
                    time.sleep(0.001)
                if task.done() and not task.cancelled() and task.exception():
                    logging.error(f"Error during client shutdown: {task.exception()}")
            except Exception as e:
                logging.error(f"Error during client shutdown: {e}")

        self.destroy_client()

    async def shutdown_clients(self, clients, quit_message):
        """Send one QUIT per server, stop each client's loops and sockets, and save history."""
        message = quit_message or "RudeChat4"

        # Do this first so the temporary tabs are not saved with the history.
        for client in clients:
            client.remove_bang_channels()
            client.loop_running = False
            client.disconnect_requested = True  # A QUIT ends the socket. That must not start a reconnect.

        async def quit_one(client):
            if client.writer is not None:
                try:
                    await asyncio.wait_for(client.send_quit(message), timeout=1)
                except Exception as e:
                    logging.debug(f"QUIT for {client.server_name} not sent: {e}")
            try:
                await asyncio.wait_for(client.shutdown_connection(), timeout=2)
            except Exception as e:
                logging.debug(f"Shutdown of {client.server_name} did not finish cleanly: {e}")

        await asyncio.gather(
            clients[0].save_all_client_channel_messages(),
            *(quit_one(client) for client in clients),
            return_exceptions=True,
        )

    def destroy_client(self):
        self.flush_nickname_colors()  # Write any colour changes still waiting for the timer.
        flush_log_writer()  # Write any chat log lines still queued before the app exits.
        try:
            if hasattr(self, 'rude_shutdown'):
                self.rude_shutdown.close()

            self.master.close()
            QApplication.quit()  # Better than sys.exit() for Qt cleanup
        except Exception as e:
            logging.error(f"Error When Destroying Client: {e}")

    # GUI
    def update_nick_channel_label(self):
        """Update the label with the current nickname and channel."""
        nickname = self.irc_client.nickname if self.irc_client.nickname else "Nickname"
        channel = self.irc_client.current_channel if self.irc_client.current_channel else "#Channel"
        user_mode = self.get_user_mode(nickname, channel)
        mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''
        self.id_label.setText( f"{mode_symbol}{nickname} | {channel}" + " ▷" )

    def update_users_label(self):
        try:
            if self.irc_client.is_away:
                away_text = f"You're Away"
                self.user_selector_label.setText(away_text)
                self.user_selector_label.setStyleSheet("color: red;")
            else:
                user_num = len(self.irc_client.channel_users.get(self.irc_client.current_channel, []))

                if user_num == 0:
                    user_num = self.user_selector_list.count()

                back_text = f"Users ({user_num})"
                self.user_selector_label.setText(back_text)
                self.user_selector_label.setStyleSheet(f"color: {self.window_fg};")

        except AttributeError as e:
            logging.error(f"AttributeError in update_users_label: {e}")
            return
        except Exception as e:
            logging.error(f"Exception in update_users_label: {e}")
            return

    def update_channel_label(self):
        channel_num = len(self.irc_client.joined_channels)
        label_text = f"Channels ({channel_num})"
        self.channel_selector_label.setText(label_text)

    def clear_topic_label(self):
        self.topic_label.setText("Topic: ")

    def clear_user_list(self):
        self.user_selector_list.clear()

    def clear_text_widget(self):
        # Text still being decoded for the old view must not land in the new one.
        self.display_generation += 1
        self.chat_box.clear()

    def clear_chat_window(self):
        current_channel = self.irc_client.current_channel

        if current_channel:
            self.clear_text_widget()
            self.irc_client.channel_messages.setdefault(self.irc_client.server, {})[current_channel] = []

    def reload_macros(self):
        loop = current_loop()
        spawn(self.irc_client.update_available_macros(), loop=loop)

    def join_clicked_channel(self, channel):
        """Run /join for a channel name the user clicked in the chat view or topic."""
        client = self.irc_client
        spawn(client.join_and_who(channel), name="join_clicked_channel", loop=client.loop)

    def start_upload(self):
        """Pick a file here, in a Qt slot, so no dialog opens while the asyncio loop is running."""
        filename, _ = QFileDialog.getOpenFileName(self, 'Open File')
        if filename and self.confirm_upload(filename):
            spawn(self.irc_client.handle_upload(filename), name="handle_upload", loop=self.irc_client.loop)

    def confirm_upload(self, filename):
        """Ask before the file leaves the machine. Anything but Yes cancels."""
        box = QMessageBox(QMessageBox.Icon.Question, "Upload File", upload_question(filename, UPLOAD_URL),
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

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

    def reset_nick_colors(self):
        self.nickname_colors = self.load_nickname_colors()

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

    def force_click(self, channel=None):
        if channel and self.channel_selector_list.count() > 0:
            for index in range(self.channel_selector_list.count()):
                item = self.channel_selector_list.item(index)
                if item.text() == channel:
                    self.channel_selector_list.setCurrentItem(item)
                    self.channel_selector_list.setFocus()
                    self.on_channel_click()
                    break
        else:
            if self.channel_selector_list.count() > 0:
                first_item = self.channel_selector_list.item(0)
                self.channel_selector_list.setCurrentItem(first_item)
                self.channel_selector_list.setFocus()
                self.on_channel_click()

    def pop_out_return(self, channel):
        self.force_click(channel)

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

    def show_startup_art(self):
        splash_directory = os.path.join(G_SOURCE_DIR, "Resources/Splashes")

        try:
            # List all .txt files in the Splash directory
            txt_files = [f for f in os.listdir(splash_directory) if f.endswith(".txt")]

            if not txt_files:
                raise FileNotFoundError("No .txt files found in the Splash directory")

            # Choose a random .txt file
            random_art_file = random.choice(txt_files)
            art_path = os.path.join(splash_directory, random_art_file)

            with open(art_path, "r", encoding='utf-8') as art_file:
                art_content = art_file.read()

                # Escape color codes in the art content
                escaped_art_content = escape_color_codes(art_content)

                self.insert_text_widget(escaped_art_content)
        except FileNotFoundError as e:
            logging.error(f"Error displaying startup art: {e}")

    # Event Handling
    def on_server_change(self, event):
        # Get the selected server name and its index
        selected_server_index = self.server_selector_box.currentIndex()
        selected_server = self.server_selector_box.currentText()
        
        # Handle the case where the index is -1 (e.g., during QComboBox.clear())
        if selected_server_index == -1:
            return

        # Extract the clean server name
        clean_name = selected_server.split(" ")
        actual_server = clean_name[0]

        # Replace self.irc_client with the client instance associated with the selected server.
        self.irc_client = self.clients.get(actual_server, None)

        # If the IRC client exists, which it will.
        if self.irc_client:
            # Set the property on the correct (new) client object
            self.irc_client.current_server = actual_server 
            
            # Set the server name in the RudeChatClient instance
            self.irc_client.set_server_name(actual_server)

            # Set the currently selected channel to None
            self.irc_client.current_channel = None

            # Set the GUI reference and update the GUI components
            self.irc_client.set_gui(self)
            self.irc_client.update_gui_channel_list()

            # Clear Widgets
            self.clear_topic_label()
            self.clear_user_list()
            self.clear_text_widget()

            # Display the MOTD if available
            self.show_startup_art()
            self.irc_client.display_server_motd(actual_server)
            self.update_users_label()
            self.highlight_who_channels()
            self.update_channel_label()
            
            # Store the foreground and background colors for the selected server
            self.server_colors[selected_server_index] = {'fg': self.list_server_fg, 'bg': self.list_channel_current_bg}

            if self.previous_server_index is not None:
                if self.previous_server_index != selected_server_index:
                    # Check if the previous server color is not a mention or activity highlight before updating
                    prev_bg = self.server_colors[self.previous_server_index].get('bg', '')
                    if prev_bg not in [self.irc_client.activity_note_color, self.irc_client.mention_note_color]:
                        self.server_colors[self.previous_server_index] = {'bg': self.list_bg, 'fg': self.list_server_fg}

        for server_index, colors in self.server_colors.items():
            # Check if the server_index is valid (index is within the current count)
            if server_index >= 0 and server_index < self.server_selector_box.count():
                # Get the stored foreground and background colors
                fg_color_str = colors.get('fg', self.list_server_fg)
                bg_color_str = colors.get('bg', self.list_bg)

                # Convert color strings to QColor objects
                fg_color = QColor(fg_color_str)
                bg_color = QColor(bg_color_str)
                
                # Set Foreground Color
                self.server_selector_box.setItemData(
                    server_index,
                    fg_color,
                    Qt.ItemDataRole.ForegroundRole  # The role for foreground color
                )
                
                # Set Background Color
                self.server_selector_box.setItemData(
                    server_index,
                    bg_color,
                    Qt.ItemDataRole.BackgroundRole  # The role for background color
                )

        # Update the previous_server_index to the currently selected server index
        self.previous_server_index = selected_server_index
        return

    def on_channel_click(self):
            try:
                # Get index of clicked item
                clicked_index = self.channel_selector_list.currentRow()
                
                # Ensure an item is actually selected/clicked
                clicked_channel_item = self.channel_selector_list.item(clicked_index)
                if clicked_channel_item is None:
                    return
                    
                clicked_channel_name = clicked_channel_item.text()
                current_selected_channel = self.irc_client.current_channel

                # Ready to type, also when the channel clicked is the one already open
                self.text_field.setFocus()

                # Check if the channel is already selected
                if clicked_channel_name == current_selected_channel:
                    # Log the skip and return early
                    logging.debug(f"Channel {clicked_channel_name} is already active. Skipping switch.")
                    return 
                
                # Set background of currently selected channel back to default
                if current_selected_channel:
                    for i in range(self.channel_selector_list.count()):
                        if self.channel_selector_list.item(i).text() == current_selected_channel:
                            self.channel_selector_list.item(i).setBackground(QColor(self.list_bg))
                            break

                # Switch to the new channel
                self.switch_channel(clicked_channel_name)

                # Turn background blue
                self.channel_selector_list.item(clicked_index).setBackground(QColor(self.list_channel_current_bg))
                
                # Update other GUI elements
                self.highlight_away_users()
                self.update_users_label()

                # Remove the clicked channel from highlighted_channels dictionary
                if self.irc_client.server_name in self.irc_client.highlighted_channels:
                    server_highlighted_channels = self.irc_client.highlighted_channels[self.irc_client.server_name]
                    if clicked_channel_name in server_highlighted_channels:
                        del server_highlighted_channels[clicked_channel_name]

                QTimer.singleShot(110, self.scroll_on_channel_click)

            except AttributeError as e:
                logging.error(f"AttributeError in on_channel_click: {e}")
                return
            except Exception as e:
                logging.error(f"Exception in on_channel_click: {e}")

    def display_last_messages(self, channel=None, num=800, server_name=None):
            if server_name is not None and channel is not None:
                try:
                    # Ensure the client is accessible.
                    messages = self.irc_client.channel_messages[server_name][channel]
                    # Slice the list to get the oldest to newest messages
                    messages_to_process = messages[-num:] 
                except Exception as e:
                    logging.error(f"Exception on dictionary lookup display_last_messages: {e}")
                    messages_to_process = []
                
                if messages_to_process:
                    self.start_decoder(messages_to_process)
                else:
                    self.pinned_generation = None  # Nothing is coming to wait for

            else:
                logging.info(f"display_last_messages: given server_name \'{server_name}\' or given channel \'{channel}\' is None")

    def switch_channel(self, channel_name):
        try:
            server = self.irc_client.server  # Assume the server is saved in the irc_client object
        except AttributeError as e:
            logging.error(f"AttributeError in switch_channel: server assignment {e}")
            return

        # Clear the text window. The history arrives from the decoder thread after this returns, so the
        # view is pinned to the bottom until that batch is in, or it would stay at the top.
        self.clear_text_widget()
        self.pinned_generation = self.display_generation

        # Print the current channel topics dictionary

        is_channel = any(channel_name.startswith(prefix) for prefix in self.irc_client.chantypes)

        if is_channel:
            # It's a channel
            if server in self.irc_client.channel_messages:

                self.irc_client.current_channel = channel_name
                self.update_nick_channel_label()

                # Update topic label
                current_topic = self.channel_topics.get(self.irc_client.server_name, {}).get(channel_name, "N/A")
                self.topic_label.setText(f"Topic: {current_topic}")

                # Display the last messages for the current channel
                self.display_last_messages(channel_name, server_name=server)

                self.irc_client.update_gui_user_list(channel_name)

            else:
                self.insert_text_widget(f"Not a member of channel {channel_name}\n")

        else:
            self.clear_user_list()
            # Set current channel to the DM
            nickname = self.irc_client.nickname
            self.irc_client.current_channel = channel_name
            self.user_selector_list.addItem(nickname)
            self.user_selector_list.addItem(channel_name)
            self.update_nick_channel_label()

            # Display the last messages for the current DM
            self.display_last_messages(channel_name, server_name=server)

            # No topic for DMs
            self.topic_label.setText(f"{channel_name}", link_channels=False)

    async def on_enter_key(self):
        try:
            # Pasted text can hold several lines. Each one is sent on its own, like a typed line.
            lines = self.text_field.lines() or [self.text_field.text()]

            # Save each line to entry_history, except a login that holds a password
            for user_input in lines:
                if user_input and not user_input.lower().startswith('/oper '):
                    self.entry_history.append(user_input)

                    # Limit the entry_history to the last 10 messages
                    if len(self.entry_history) > 10:
                        self.entry_history.pop(0)

                    # Reset history_index to the end of entry_history
                    self.history_index = len(self.entry_history)

            self.text_field.clear()
            self.scroll_on_channel_click()
            client = self.irc_client
            limiter = client.send_limiter
            generation = limiter.generation
            if len(lines) > 1:
                limiter.queue_lines(len(lines))
                seconds = limiter.estimate(len(lines))
                if seconds >= 2:
                    client.show_text(f"Sending {len(lines)} lines, about {round(seconds)} seconds. /cancel stops the rest.\n", store=False)
            processed = 0
            try:
                for number, user_input in enumerate(lines):
                    if limiter.generation != generation:
                        break  # /cancel
                    client.user_send_failed = False
                    if self.format_shorthand_enabled:
                        user_input = shorthand_to_codes(user_input)
                    await client.command_parser(user_input)
                    if len(lines) > 1:
                        limiter.line_done()
                    processed += 1

                    # A line that never reached the server goes back in the box, with the lines after it,
                    # so it can be sent again.
                    if client.user_send_failed and user_input:
                        client.user_send_failed = False
                        if not self.text_field.text():
                            self.text_field.setText("\n".join(lines[number:]))
                        if self.entry_history and self.entry_history[-1] == lines[-1]:
                            for _ in lines[number:]:
                                if self.entry_history:
                                    self.entry_history.pop()
                            self.history_index = len(self.entry_history)
                        break
            finally:
                limiter.line_done(len(lines) - processed if len(lines) > 1 else 0)
        except Exception as e:
            logging.error(f"Error in on_enter_key: {e}")

    # Text & Formatting
    def insert_text_widget(self, message):
        """Decode ``message`` (a string or a list of strings) in the background and append it."""
        self.start_decoder(message)

    def start_decoder(self, messages):
        worker = BatchDecoderWorker(messages, self.formatter.decode_message, self.display_generation)
        worker.signals.decoded.connect(self.handle_decoded_text)
        worker.signals.done.connect(self.release_pinned_view)
        self.decode_pool.start(worker)

    def handle_decoded_text(self, formatted_text, generation):
        """Append decoded runs, unless the view was cleared after they were requested."""
        if generation != self.display_generation:
            return
        self.tag_text(formatted_text)
        if generation == self.pinned_generation:
            self.scroll_to_end()

    def release_pinned_view(self, generation):
        """The batch for a channel switch is in. Scroll to the end once more, then let the user scroll freely."""
        if generation != self.pinned_generation:
            return
        self.scroll_to_end()
        # Layout can settle after the last insert, so repeat once on the next turn of the event loop.
        QTimer.singleShot(0, lambda: self.scroll_to_end() if self.display_generation == generation else None)
        self.pinned_generation = None

    def scroll_to_end(self):
        bar = self.chat_box.verticalScrollBar()
        bar.setValue(bar.maximum())

    def tag_text(self, formatted_text):
        cursor = self.chat_box.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        # One edit block means one layout pass for the whole group instead of one per run.
        cursor.beginEditBlock()
        try:
            for text, char_format in formatted_text:
                try:
                    # Insertion happens at the end of the document,
                    # leaving the user's view/selection undisturbed
                    cursor.insertText(text, char_format)
                except Exception as e:
                    logging.error(f"Error in tag_text: {e}")
        finally:
            cursor.endEditBlock()
        self.insert_and_scroll()

    def scroll_on_channel_click(self):
        self.chat_box.moveCursor(QTextCursor.MoveOperation.End)
        self.chat_box.ensureCursorVisible()

    def insert_and_scroll(self):
        cursor = self.chat_box.textCursor()
        v_scrollbar = self.chat_box.verticalScrollBar()
        
        if cursor.hasSelection():
            return

        is_at_bottom = v_scrollbar.value() >= v_scrollbar.maximum() - 60
        
        if is_at_bottom:
            v_scrollbar.setValue(v_scrollbar.maximum())

    def generate_random_color(self):
        while True:
            # Generate random values for each channel
            r = random.randint(50, 255)
            g = random.randint(50, 255)
            b = random.randint(50, 255)

            if max(r, g, b) - min(r, g, b) > 50:
                return "#{:02x}{:02x}{:02x}".format(r, g, b)

    def highlight_away_users(self):
        try:
            # Loop through the items in the user_selector_list
            for index in range(self.user_selector_list.count()):
                # Get the user from the listbox
                user_item = self.user_selector_list.item(index)
                if not user_item:
                    continue  # If the item is not found, skip it

                # Get the user name
                user = user_item.text()
                modes_to_strip = ''.join(self.irc_client.mode_values)
                strip_user = user.lstrip(modes_to_strip)

                # Check if the user is in the away_users_dict
                if strip_user in self.irc_client.away_users_dict:
                    # Change the foreground color 
                    user_item.setForeground(QColor(self.list_user_away_fg))
                else:
                    # Reset the foreground color 
                    user_item.setForeground(QColor(self.list_user_fg))

            # Update the UI to reflect changes
            self.user_selector_list.update()

        except Exception as e:
            logging.error(f"Exception in highlight_away_users: {e}")

    def highlight_who_channels(self):
        try:
            if not hasattr(self, 'irc_client'):
                return
            if not hasattr(self.irc_client, 'activity_note_color') or not hasattr(self.irc_client, 'mention_note_color'):
                return
            # Loop through the items in the channel list
            for index in range(self.channel_selector_list.count()):
                # Get the channel item from the list
                channel_item = self.channel_selector_list.item(index)
                if not channel_item:
                    continue  # Skip if the item is not found

                # Get the channel name (assuming item text is the channel name)
                channel = channel_item.text()

                current_bg_color = channel_item.background().color().name()
                preserve_colors = [self.irc_client.activity_note_color, self.irc_client.mention_note_color]

                # Check if the channel is in the cap_who_for_chan list
                if channel in self.irc_client.cap_who_for_chan:
                    # Set foreground and background colors
                    channel_item.setForeground(QColor(self.list_channel_fg))
                    if current_bg_color not in preserve_colors:
                        channel_item.setBackground(QColor(self.list_bg))
                else:
                    # Highlight channels needing WHO request
                    channel_item.setForeground(QColor(self.list_channel_needwho_fg))
                    if current_bg_color not in preserve_colors:
                        channel_item.setBackground(QColor(self.list_bg))

        except Exception as e:
            logging.error(f"Exception in highlight_who_channels: {e}")

    # Utility
    def get_mode_symbol(self, modes):
        """Return the combined symbols for a list of modes. The client owns the logic."""
        return self.irc_client.get_mode_symbol(modes)

    def get_user_mode(self, user, channel):
        """Return the user's modes for the channel, highest rank first, or [] when the option is off."""
        return self.irc_client.get_user_mode(user, channel)

    def load_nickname_colors(self):
        """Loads the saved nickname colours for use when formatting text.
        
        Returns:
            JSON Object, where each key is a nickname and its corresponding value is a colour in hex format.
        """
        nickname_colors_path = os.path.join(G_CONFIG_DIR, 'nickname_colours.json')
        nickname_colors_path_bak = os.path.join(G_CONFIG_DIR, 'nickname_colours_bak.json')

        if not self.generate_nickname_colors:
            try:
                with open(nickname_colors_path, 'r') as file:
                    old_data = json.load(file)
                # Keep keys, but set all to window_fg
                return {nickname: self.window_fg for nickname in old_data}
            except (FileNotFoundError, json.JSONDecodeError):
                return {}
        else:
            try:
                with open(nickname_colors_path, 'r') as file:
                    nickname_colors = json.load(file)
                
                if nickname_colors:
                    first_key = next(iter(nickname_colors))
                    
                    if nickname_colors[first_key] == self.window_fg:
                        try:
                            # Attempt to load from the backup file
                            with open(nickname_colors_path_bak, 'r') as bak_file:
                                return json.load(bak_file)
                        except (FileNotFoundError, json.JSONDecodeError):
                            # If backup fails, fallback to generating random colors
                            logging.warning("Backup colors missing or corrupt. Generating new random colors.")
                            return {
                                user: (self.main_nickname_color if user == self.irc_client.nickname 
                                    else self.generate_random_color())
                                for user in nickname_colors
                            }
                    else:
                        return nickname_colors

                return {}

            except (FileNotFoundError, json.JSONDecodeError):
                return {}
            except Exception as e:
                logging.error(f"Unexpected error: {e}")
                return {}

    def schedule_nickname_colors_save(self, bak_rewrite=False, bak_check=False):
        """Mark the colour files as out of date and write them once, shortly after the last change."""
        self.colors_dirty = True
        self.colors_bak_rewrite = self.colors_bak_rewrite or bak_rewrite
        self.colors_bak_check = self.colors_bak_check or bak_check
        if not self.colors_save_timer.isActive():
            self.colors_save_timer.start()

    def flush_nickname_colors(self):
        """Write any pending nickname colour changes now. Safe to call when nothing is pending."""
        self.colors_save_timer.stop()
        if not (self.colors_dirty or self.colors_bak_rewrite or self.colors_bak_check):
            return
        bak_rewrite, bak_check = self.colors_bak_rewrite, self.colors_bak_check
        self.colors_dirty = self.colors_bak_rewrite = self.colors_bak_check = False
        if bak_rewrite:
            self.save_nickname_colors_bak()  # Writes every colour, so it also covers the missing-nick check.
        elif bak_check:
            self.update_bak_file()
        self.save_nickname_colors()

    def update_bak_file(self):
        nickname_colors_path_bak = os.path.join(G_CONFIG_DIR, 'nickname_colours_bak.json')
        
        try:
            # Load existing backup data
            if os.path.exists(nickname_colors_path_bak):
                with open(nickname_colors_path_bak, 'r') as file:
                    bak_data = json.load(file)
            else:
                return

            # Find keys in current session that aren't in the backup
            new_keys_found = False
            for nickname in self.nickname_colors:
                if nickname not in bak_data:
                    if nickname == self.irc_client.nickname:
                        bak_data[nickname] = self.main_nickname_color
                    else:
                        bak_data[nickname] = self.generate_random_color()
                    new_keys_found = True

            # Only write to disk if we actually added something new
            if new_keys_found:
                write_text_atomically_sync(nickname_colors_path_bak, json.dumps(bak_data, indent=2))
                #logging.info(f"Updated {nickname_colors_path_bak} with new nicknames.")

        except Exception as e:
            logging.error(f"Failed to update backup file: {e}")

    def save_nickname_colors_bak(self):
        clean_nicks = clean_nicknames(self.nickname_colors)
        nickname_colors_path_bak = os.path.join(G_CONFIG_DIR, 'nickname_colours_bak.json')
        try:
            write_text_atomically_sync(nickname_colors_path_bak, json.dumps(clean_nicks, indent=2))
        except Exception as e:
            logging.error(f"An unexpected error occurred while saving nickname colors bak: {e}. Unable to save nickname colors.")

    def save_nickname_colors(self):
        clean_nicks = clean_nicknames(self.nickname_colors)
        nickname_colors_path = os.path.join(G_CONFIG_DIR, 'nickname_colours.json')
        
        try:
            write_text_atomically_sync(nickname_colors_path, json.dumps(clean_nicks, indent=2))
        except Exception as e:
            logging.error(f"An unexpected error occurred while saving nickname colors: {e}. Unable to save nickname colors.")

    def the_force_click(self, index):
        # Set background of currently selected channel back to default
        current_selected_channel = self.irc_client.current_channel
        if self.log_on:
            logging.debug(f"the_force_click current_channel {current_selected_channel}")
        if current_selected_channel:
            for i in range(self.channel_selector_list.count()):
                item = self.channel_selector_list.item(i)  # Get the QListWidgetItem
                if item.text() == current_selected_channel:
                    # Reset background color to default
                    item.setBackground(QColor(self.list_bg))
                    break

        # Get index of clicked item
        clicked_index = index
        if self.log_on:
            logging.debug(f"Simulated Clicked Index: {clicked_index}")
        if clicked_index is not None and clicked_index >= 0:
            clicked_item = self.channel_selector_list.item(clicked_index)
            clicked_channel = clicked_item.text()
            if self.log_on:
                logging.debug(f"Clicked Channel: {clicked_channel}")

            self.switch_channel(clicked_channel)
            self.text_field.setFocus()
            if self.log_on:
                logging.debug(f"Switching channels...")

            # Change background color of the clicked channel to blue
            if self.log_on:
                logging.debug(f"Recolor background hit")
            clicked_item.setBackground(QColor(self.list_channel_select_bg))
            self.highlight_away_users()
            self.update_users_label()
            if self.log_on:
                logging.debug(f"Finished with GUI update.")

            # Remove the clicked channel from highlighted_channels dictionary
            if self.irc_client.server_name in self.irc_client.highlighted_channels:
                server_highlighted_channels = self.irc_client.highlighted_channels[self.irc_client.server_name]
                if clicked_channel in server_highlighted_channels:
                    del server_highlighted_channels[clicked_channel]
            self.scroll_on_channel_click()
