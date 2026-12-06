#!/usr/bin/env python3
from rudechat4.shared_imports import *
from rudechat4.global_variables import *

from rudechat4.rude_client import RudeChatClient

from rudechat4.Components.rude_channel_list_widget import RudeChannelListWidget
from rudechat4.Components.rude_message_entry import RudeMessageEntry
from rudechat4.Components.rude_server_list_widget import RudeServerListWidget
from rudechat4.Components.rude_text_browser import RudeTextBrowser
from rudechat4.Util.config_values import checked_color, checked_font_size
from rudechat4.Components.rude_user_list_widget import *

from rudechat4.GUI.list_window import ChannelListWindow
from rudechat4.GUI.rude_colours import RudeColours
from rudechat4.GUI.rude_config_gui import RudeConfigGui
from rudechat4.GUI.rude_config_server import RudeConfigServer
from rudechat4.GUI.rude_popout import RudePopout
from rudechat4.GUI.rude_shutdown import RudeShutdown
from rudechat4.GUI.user_data_display import RudeUserData

from rudechat4.Util.nick_cleaner import clean_nicknames
from rudechat4.Util.rude_logger import configure_logging

class BatchDecoderWorkerSignals(QObject):
    # This signal carries BOTH formatted_text (list) AND urls (list)
    message_decoded = pyqtSignal(list, list) 
    
    # Signal batch completion
    finished = pyqtSignal()

class BatchDecoderWorker(QRunnable):
    def __init__(self, messages_input, decoder_func, find_urls_func): 
        super().__init__()
        
        # Unify the input: wrap a single string in a list
        if isinstance(messages_input, str):
            self.messages_list = [messages_input]
        elif isinstance(messages_input, list):
            self.messages_list = messages_input
        else:
            self.messages_list = []
            
        self.decoder_func = decoder_func
        self.find_urls_func = find_urls_func
        self.signals = BatchDecoderWorkerSignals()

    def run(self):
        """Processes all messages sequentially and emits results on message_decoded."""
        for message in self.messages_list:
            try:
                formatted_text = self.decoder_func(message)
                
                urls = self.find_urls_func(message)
                
                # Emit formatted_text and urls
                self.signals.message_decoded.emit(formatted_text, urls)
                
            except Exception as e:
                logging.error(f"BatchDecoderWorker error: {e} for message: {message}...")
        
        self.signals.finished.emit()

class TabEventFilter(QObject):
    def __init__(self, gui):
        super().__init__()
        self.gui = gui
        self.command_list = [
            'join', 'query', 'cq', 'quote', 'mentions', 'away', 'back', 'msg', 'ctcp', 'mode', 'who', 'whois', 'part', 'time',
            'me', 'list', 'sw', 'topic', 'names', 'banlist', 'nick', 'ping', 'quit', 'help', 'fortune', 'cowsay', 'ignore',
            'unignore', 'kick', 'invite', 'clear', 'mac', 'notice', 'connect', 'disconnect', 'detach', 'watch', 'broadcast',
            'logs', 'fortunes', 'macros', 'swhois', 'mock'
        ]

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Tab:
            self.handle_tab_complete()
            return True  # Block TAB behavior
        return super().eventFilter(obj, event)

    def handle_tab_complete(self):
            try:
                current_text = self.gui.text_field.text()
                cursor_pos = self.gui.text_field.cursorPosition()

                # Find the last word before the cursor
                before_cursor = current_text[:cursor_pos]
                last_word = before_cursor.split()[-1] if before_cursor else ""
                is_first_word = before_cursor == last_word
                
                if not last_word:
                    return

                # Only complete a command if it starts with '/' AND the last word is the command itself
                if current_text.startswith('/') and is_first_word:
                    command_input = last_word.lstrip('/')
                    matched_command = self.find_closest_match(command_input, self.command_list)
                    
                    if matched_command:
                        prefix = before_cursor[:-len(last_word)]
                        # Ensure the command is correctly prefixed with /
                        new_text = prefix + '/' + matched_command + " "
                        new_text += current_text[cursor_pos:]  # Preserve text after cursor
                        
                        self.gui.text_field.setText(new_text)
                        # Set cursor position to the end of the newly inserted space
                        self.gui.text_field.setCursorPosition(len(prefix) + 1 + len(matched_command) + 1) 
                    return
                
                # Get list of usernames from QListWidget
                user_list = [self.gui.user_selector_list.item(i).text() for i in range(self.gui.user_selector_list.count())]

                # Find the closest match for a nickname
                matched_name = self.find_closest_match(last_word, user_list)

                # Replace the last word with the matched nickname
                if matched_name:
                    prefix = before_cursor[:-len(last_word)]
                    new_text = prefix + matched_name

                    if current_text.lstrip().startswith(last_word):
                        new_text += f"{self.gui.tab_complete_terminator} "
                        new_cursor_pos = len(prefix) + len(matched_name) + len(self.gui.tab_complete_terminator) + 1
                    else:
                        new_text += f" "
                        # Move cursor to end of space
                        new_cursor_pos = len(prefix) + len(matched_name) + 1

                    new_text += current_text[cursor_pos:]  # Preserve text after cursor

                    self.gui.text_field.setText(new_text)
                    self.gui.text_field.setCursorPosition(new_cursor_pos)
                return
            except Exception as e:
                logging.error(f"Error in TabEventFilter.handle_tab_complete: {e}")
                return

    def find_closest_match(self, input_text, user_list):
        """Returns the closest match to input_text from user_list (case insensitive), after stripping mode prefixes."""

        input_text = input_text.lower()

        # Strip any mode characters
        modes_to_strip = ''.join(self.gui.irc_client.mode_values)

        # Remove any leading modes from each username in the list
        def strip_modes(username):
            for mode in modes_to_strip:
                if username.startswith(mode):
                    username = username[1:]
            return username

        # Get matches after stripping modes
        matches = [
            user for user in user_list
            if strip_modes(user).lower().startswith(input_text)
        ]

        # Strip modes from the match
        matched_nick = matches[0] if matches else None
        if matched_nick is None:
            return

        plain_nickname = matched_nick.lstrip(modes_to_strip)

        return plain_nickname

class ArrowKeyEventFilter(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent

    def eventFilter(self, obj, event):
        if obj == self.parent.text_field and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Up:
                self.parent.show_previous_entry()
                return True
            elif event.key() == Qt.Key.Key_Down:
                self.parent.show_next_entry()
                return True
        return super().eventFilter(obj, event)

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

        self.irc_colors = {
            '00': '#ffffff', '01': '#000000', '02': '#0000AA', '03': '#00AA00',
            '04': '#AA0000', '05': '#AA5500', '06': '#AA00AA', '07': '#FFAA00',
            '08': '#FFFF00', '09': '#00ff00', '10': '#00AAAA', '11': '#00FFAA',
            '12': '#2576ff', '13': '#ff00ff', '14': '#AAAAAA', '15': '#D3D3D3',
            '16': '#470000', '17': '#472100', '18': '#474700', '19': '#324700',
            '20': '#004700', '21': '#00472c', '22': '#004747', '23': '#002747',
            '24': '#000047', '25': '#2e0047', '26': '#470047', '27': '#47002a',
            '28': '#740000', '29': '#743a00', '30': '#747400', '31': '#517400',
            '32': '#007400', '33': '#007449', '34': '#007474', '35': '#004074',
            '36': '#000074', '37': '#4b0074', '38': '#740074', '39': '#740045',
            '40': '#b50000', '41': '#b56300', '42': '#b5b500', '43': '#7db500',
            '44': '#00b500', '45': '#00b571', '46': '#00b5b5', '47': '#0063b5',
            '48': '#0000b5', '49': '#7500b5', '50': '#b500b5', '51': '#b5006b',
            '52': '#ff0000', '53': '#ff8c00', '54': '#ffff00', '55': '#b2ff00',
            '56': '#00ff00', '57': '#00ffa0', '58': '#00ffff', '59': '#008cff',
            '60': '#0000ff', '61': '#a500ff', '62': '#ff00ff', '63': '#ff0098',
            '64': '#ff5959', '65': '#ffb459', '66': '#ffff71', '67': '#cfff60',
            '68': '#6fff6f', '69': '#65ffc9', '70': '#6dffff', '71': '#59b4ff',
            '72': '#5959ff', '73': '#c459ff', '74': '#ff66ff', '75': '#ff59bc', 
            '76': '#ff9c9c', '77': '#ffd39c', '78': '#ffff9c', '79': '#e2ff9c', 
            '80': '#9cff9c', '81': '#9cffdb', '82': '#9cffff', '83': '#9cd3ff', 
            '84': '#9c9cff', '85': '#dc9cff', '86': '#ff9cff', '87': '#ff94d3', 
            '88': '#000000', '89': '#131313', '90': '#282828', '91': '#363636', 
            '92': '#4d4d4d', '93': '#656565', '94': '#818181', '95': '#9f9f9f',
            '96': '#bcbcbc', '97': '#e2e2e2', '98': '#ffffff'
        }

        # Initialise layout
        self.init_layout()

        # Initialise other instance variables
        self.set_misc_variables()

        # Set GUI Theme
        self.set_gui_theme()

        # Initialise client
        self.init_client()

        self.master.chat_upload_file_action.triggered.connect(lambda: self.irc_client.loop.create_task(self.irc_client.handle_upload(), name="handle_upload"))
        self.master.chat_clear_chat_action.triggered.connect(self.clear_chat_window)
        self.master.chat_reload_macros_action.triggered.connect(self.reload_macros)
        self.master.colors_color_selector_action.triggered.connect(self.open_color_selector)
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
            config.read(config_file)

        # A missing file, section or key gives the default. A colour or font size
        # Qt can't use is logged and replaced by its default.
        def color(section, option, default):
            return checked_color(config.get(section, option, fallback=default), default, option)

        def size(section, option, default=12):
            return checked_font_size(config.get(section, option, fallback=default), default, option)

        self.window_bg = color('Chat', 'window_bg', '#1b1e20')
        self.window_fg = color('Chat', 'window_fg', '#C0FFEE')
        self.window_font_family = config.get('Chat', 'window_font_family', fallback='Courier')
        self.window_font_size = size('Chat', 'window_font_size')
        self.chat_bg = color('Chat', 'chat_bg', '#1b1e20')
        self.chat_fg = color('Chat', 'chat_fg', '#C0FFEE')
        self.chat_font_family = config.get('Chat', 'chat_font_family', fallback='Courier')
        self.chat_font_size = size('Chat', 'chat_font_size')
        self.entry_bg = color('Entry', 'entry_bg', '#1b1e20')
        self.entry_fg = color('Entry', 'entry_fg', '#C0FFEE')
        self.entry_selected_bg = color('Entry', 'entry_selected_bg', '#C0FFEE')
        self.entry_font_family = config.get('Entry', 'entry_font_family', fallback='Courier')
        self.entry_font_size = size('Entry', 'entry_font_size')
        self.list_bg = color('Lists', 'list_bg', '#1b1e20')
        self.list_server_fg = color('Lists', 'list_server_fg', '#C0FFEE')
        self.list_channel_fg = color('Lists', 'list_channel_fg', '#C0FFEE')
        self.list_font_family = config.get('Lists', 'list_font_family', fallback='Courier')
        self.list_font_size = size('Lists', 'list_font_size')
        self.list_channel_current_bg = color('Lists', 'list_channel_current_bg', 'blue')
        self.list_channel_select_bg = color('Lists', 'list_channel_select_bg', 'blue')
        self.list_channel_needwho_fg = color('Lists', 'list_channel_needwho_fg', '#a4a4a4')
        self.list_user_fg = color('Lists', 'list_user_fg', '#C0FFEE')
        self.list_user_away_fg = color('Lists', 'list_user_away_fg', '#4c6c3b')
        self.main_nickname_color = color('Utility', 'main_nickname_color', '#39ff14')
        self.generate_nickname_colors = config.getboolean('Utility', 'generate_nickname_colors', fallback=True)
        self.minimize_to_tray = config.getboolean('Utility', 'minimize_to_tray', fallback=True)
        self.log_on = config.getboolean('Utility', 'turn_logging_on', fallback=False)
        self.tab_complete_terminator = config.get('Utility', 'tab_complete_terminator', fallback=':')
        self.scrollbar_bg = color('Utility', 'scrollbar_bg', '#2a2e32')
        self.url_color = color('Utility', 'url_color', '#3d85c6')

    def init_layout(self):

        self.topic_label = QLabel(self, text="Topic: ")
        self.topic_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.topic_label.setWordWrap(True)

        self.gridLayout.addWidget(self.topic_label, 0, 0, 1, 2)

        self.chat_box = RudeTextBrowser(self)
        self.chat_box.setReadOnly(True)
        self.chat_box.setAcceptRichText(True)

        self.gridLayout.addWidget(self.chat_box, 1, 0, 3, 2)

        self.id_label = QLabel(self, text="Nickname | #Channel ▶")

        self.gridLayout.addWidget(self.id_label, 4, 0, 1, 1)

        self.text_field = RudeMessageEntry(self)
        self.text_field.setFrame(False)
        self.arrow_key_filter = ArrowKeyEventFilter(self)
        self.text_field.installEventFilter(self.arrow_key_filter)
        self.tab_filter = TabEventFilter(self)
        self.text_field.installEventFilter(self.tab_filter)
        self.text_field.setPlaceholderText("Connecting... please wait...")
        self.text_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        # self.text_field.sizePolicy().setHorizontalStretch(0)
        # self.text_field.sizePolicy().setVerticalStretch(0)
        # self.text_field.sizePolicy().setHeightForWidth(self.text_field.sizePolicy().hasHeightForWidth())
        QTimer.singleShot(0, self.bind_return_key)

        self.gridLayout.addWidget(self.text_field, 4, 1, 1, 1)

        self.user_selector_label = QLabel(self, text="Users (0)")
        self.user_selector_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        self.gridLayout.addWidget(self.user_selector_label, 0, 2, 1, 1)

        self.user_selector_list = RudeUserListWidget(self)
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

        self.server_selector_box = QComboBox(self)
        self.server_selector_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.server_selector_box.currentIndexChanged.connect(self.on_server_change)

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
        # Channels
        QShortcut(QKeySequence("Ctrl+]"), self, activated=self.cycle_channel_selection_down)
        QShortcut(QKeySequence("Ctrl+["), self, activated=self.cycle_channel_selection_up)
        QShortcut(QKeySequence("PgUp"), self, activated=self.cycle_channel_selection_up)
        QShortcut(QKeySequence("PgDown"), self, activated=self.cycle_channel_selection_down)

        # Servers
        QShortcut(QKeySequence("Ctrl+Shift+\\"), self, activated=self.cycle_server_selection)

        # Windows
        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.open_gui_config_window)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.open_client_config_window)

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
        chat_font = QFont(self.chat_font_family, self.chat_font_size)
        self.chat_box.setFont(chat_font)

        # Apply Topic Label Theme
        self.topic_label.setStyleSheet(f"""
            color: {self.window_fg};
            background-color: {self.window_bg};
            font-family: {self.window_font_family};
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
            font-family: {self.chat_font_family};
            font-size: {self.chat_font_size}px;
        """)

        # Apply Input Field Theme
        self.text_field.setStyleSheet(f"""
            color: {self.entry_fg};
            background-color: {self.entry_bg};
            selection-background-color: {self.entry_selected_bg};
            font-family: {self.entry_font_family};
            font-size: {self.entry_font_size}px;
        """)

        # Apply User List Theme
        self.user_selector_list.setStyleSheet(f"""
            color: {self.list_user_fg};
            background-color: {self.list_bg};
            font-family: {self.list_font_family};
            font-size: {self.list_font_size}px;
        """)

        # Apply Server List Theme
        # self.server_selector_list.setStyleSheet(f"""
        #     color: {self.list_server_fg};
        #     background-color: {self.list_bg};
        #     font-family: {self.list_font_family};
        #     font-size: {self.list_font_size}px;
        # """)

        # Apply Channel List Theme
        self.channel_selector_list.setStyleSheet(f"""
            color: {self.list_channel_fg};
            background-color: {self.list_bg};
            font-family: {self.list_font_family};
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

        """)

        # Apply Labels (User, Server, and Channel Sections)
        self.user_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")
        # self.server_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")
        self.channel_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")

        # Apply Message ID Label Theme
        self.id_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")

        # Apply Topic Label Theme
        self.topic_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")

        # Apply Selection Colors
        # self.server_selector_list.setStyleSheet(self.server_selector_list.styleSheet() + f"selection-background-color: {self.list_channel_current_bg};")
        self.channel_selector_list.setStyleSheet(self.channel_selector_list.styleSheet() + f"selection-background-color: {self.list_channel_current_bg};")
        self.highlight_who_channels()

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
        self.url_pattern = re.compile(r'(\w+://[^\s()<>]*\([^\s()<>]*\)[^\s()<>]*(?<![.,;!?])|www\.[^\s()<>]*\([^\s()<>]*\)[^\s()<>]*(?<![.,;!?])|\w+://[^\s()<>]+(?<![.,;!?])|www\.[^\s()<>]+(?<![.,;!?]))')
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
        self.load_nickname_colors()
        self.reset_nick_colors()

    def bind_return_key(self):
        loop = asyncio.get_event_loop()
        self.text_field.returnPressed.connect(lambda: loop.create_task(self.on_enter_key(), name="on_enter_key"))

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
        self.irc_client.loop.create_task(self.irc_client.tray_quit())

    def restore_from_tray(self):
        self.master.show()
        self.master.setWindowState(Qt.WindowState.WindowActive)
        self.master.raise_()
        self.master.activateWindow()
        self.iconed = False

    def send_to_tray(self):
        """Minimize the window to the system tray."""
        if not self.minimize_to_tray:
            return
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
            if sender is not None:
                self.tray_icon.showMessage("RudeChat", f"{usrchan}/{sender}: {message}", QSystemTrayIcon.MessageIcon.Information, 3000)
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
            irc_client.tasks["load_ascii_art_macros"] = asyncio.create_task(irc_client.load_ascii_art_macros(), name="load_ascii_art_macros_task")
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
            irc_client.tasks["keep_alive"] = asyncio.create_task(irc_client.keep_alive(config_file), name="keep_alive_task")
        except Exception as e:
            logging.error(f"Error starting keep_alive task: {e}")

        try:
            irc_client.tasks["auto_save"] = asyncio.create_task(irc_client.auto_save(), name="auto_save_task")
        except Exception as e:
            logging.error(f"Error starting auto_save task: {e}")

        try:
            irc_client.tasks["auto_trim"] = asyncio.create_task(irc_client.auto_trim(), name="auto_trim_task")
        except Exception as e:
            logging.error(f"Error starting auto_trim task: {e}")

        try:
            irc_client.tasks["handle_incoming_message"] = asyncio.create_task(irc_client.handle_incoming_message(config_file), name="handle_incoming_message_task")
        except Exception as e:
            logging.error(f"Error starting handle_incoming_message task: {e}")

        try:
            irc_client.tasks["auto_who"] = asyncio.create_task(irc_client.request_who_for_all_channels(), name="auto_who_task")
        except Exception as e:
            logging.error(f"Error starting auto_who task: {e}")

        try:
            irc_client.tasks["auto_away"] = asyncio.create_task(irc_client.away_watcher(), name="auto_away_task")
        except Exception as e:
            logging.error(f"Error starting auto_away task: {e}")

        try:
            irc_client.tasks["auto_clean"] = asyncio.create_task(irc_client.the_cleaner(), name="auto_clean")
        except Exception as e:
            logging.error(f"Error starting auto_clean task: {e}")

        try:
            irc_client.tasks["away_update"] = asyncio.create_task(irc_client.away_updater(), name="away_update")
        except Exception as e:
            logging.error(f"Error starting away_updater task: {e}")

        try:
            irc_client.tasks["el_worker"] = asyncio.create_task(irc_client.the_worker(), name="la_worker")
        except Exception as e:
            logging.error(f"Error starting the_worker task: {e}") #thread_killer

        try:
            irc_client.tasks["who_missing_users"] = asyncio.create_task(irc_client.request_who_for_missing_users(), name="who_missing")
        except Exception as e:
            logging.error(f"Error starting request_who_for_missing_users task: {e}")

        try:
            irc_client.tasks["thread_killer"] = asyncio.create_task(irc_client.thread_killer(), name="thread_killer")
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

                loop.create_task(client.send_away_notification(away_message), name="away_client_task")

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
            if self.irc_client.server_name in self.irc_client.away_servers:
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

                if self.irc_client.server_name in self.irc_client.away_servers:
                    self.irc_client.away_servers.remove(self.irc_client.server_name)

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
        self.chat_box.clear()

    def clear_chat_window(self):
        current_channel = self.irc_client.current_channel

        if current_channel:
            self.chat_box.clear()
            self.irc_client.channel_messages[self.irc_client.server][current_channel] = []

    def reload_macros(self):
        loop = asyncio.get_event_loop()
        loop.create_task(self.irc_client.update_available_macros())

    def open_color_selector(self):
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
            if usr in self.irc_client.who_user_data:
                who_info = self.irc_client.who_user_data[usr]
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
                self.irc_client.loop.create_task(self.irc_client.connect_to_specific_server(server_name))
        except Exception as e:
            logging.error(f"Error in new_server_config_connect: {e}")

    def open_client_config_window(self):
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
            self.main_window.close()

        def on_config_window_close():
            QTimer.singleShot(100, after_config_window_close)
            QTimer.singleShot(200, close_window)
            return

        self.main_window = QWidget()
        self.main_window.setWindowIcon(QIcon(ICON_FILE))
        self.main_window.setWindowTitle("Rude Server configuration")
        self.main_window.resize(450, 500)

        files = os.listdir(G_CONFIG_DIR)
        config_files = [f for f in files if f.endswith(".rudeserver")]
        config_files.sort()

        if not config_files:
            QMessageBox.warning(self.main_window, "Warning", "No configuration files found.")
            self.main_window.close()
            return

        self.main_window.layout = QVBoxLayout(self.main_window)
        self.main_window.setContentsMargins(0, 0, 0, 0)

        config_window = RudeConfigServer(self.main_window, os.path.join(G_CONFIG_DIR, config_files[0]), on_config_window_close)

        def on_config_change(event):
            selected_config_file = selected_config_file_var.currentText()
            config_window.load_file(os.path.join(G_CONFIG_DIR, selected_config_file))

        # Instruction label
        instruction_label = QLabel("To create a new config file change the Server Name, then change the data in the fields to match the new server, when apply is clicked the file is saved. Any newly added server(s) connects automatically. Please do not use spaces or periods in server names, you'll have a bad time.")
        instruction_label.setWordWrap(True)
        self.main_window.layout.addWidget(instruction_label)

        # Menu to choose configuration file
        selected_config_file_var = QComboBox()
        selected_config_file_var.addItems(config_files)
        selected_config_file_var.currentIndexChanged.connect(on_config_change)
        self.main_window.layout.addWidget(selected_config_file_var)

        self.main_window.layout.addWidget(config_window)

        save_button = QPushButton("Apply")
        save_button.clicked.connect(config_window.save_config)
        self.main_window.layout.addWidget(save_button)

        self.main_window.show()

    def open_gui_config_window(self):
        def after_config_window_close():
            self.read_config()
            self.apply_settings()

        def close_window():
            self.main_window.close()

        def on_config_window_close():
            QTimer.singleShot(100, after_config_window_close)
            QTimer.singleShot(200, close_window)
            return

        self.main_window = QWidget()
        self.main_window.setWindowTitle("Rude GUI configuration")
        self.main_window.setWindowIcon(QIcon(ICON_FILE))
        self.main_window.resize(450, 500)

        config_file = os.path.join(G_CONFIG_DIR, 'gui_config.ini')

        self.main_window.layout = QVBoxLayout(self.main_window)
        self.main_window.setContentsMargins(0, 0, 0, 0)

        config_window = RudeConfigGui(self.main_window, config_file, on_config_window_close)

        self.main_window.layout.addWidget(config_window)

        save_button = QPushButton("Apply")
        save_button.clicked.connect(config_window.save_config)
        self.main_window.layout.addWidget(save_button)

        self.main_window.show()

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
                escaped_art_content = self.escape_color_codes(art_content)

                self.insert_text_widget(escaped_art_content)
        except FileNotFoundError as e:
            logging.error(f"Error displaying startup art: {e}")

    def escape_color_codes(self, line):
        # Escape color codes in the string
        escaped_line = re.sub(r'\\x([0-9a-fA-F]{2})', lambda match: bytes.fromhex(match.group(1)).decode('utf-8'), line)

        return escaped_line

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
                    # Create a single worker for the entire batch
                    worker = BatchDecoderWorker(
                        messages_to_process, 
                        self.decoder, 
                        self.find_urls # Pass the method that finds URLs because why not
                    )
                    
                    # Connect the signal to a new handler (or your existing one)
                    # The handle_decoded_text method is now used for *each* message
                    worker.signals.message_decoded.connect(self.handle_decoded_text)
                    
                    # Start the batch worker
                    QThreadPool.globalInstance().start(worker)
                
            else:
                logging.info(f"display_last_messages: given server_name \'{server_name}\' or given channel \'{channel}\' is None")

    def switch_channel(self, channel_name):
        try:
            server = self.irc_client.server  # Assume the server is saved in the irc_client object
        except AttributeError as e:
            logging.error(f"AttributeError in switch_channel: server assignment {e}")
            return

        # Clear the text window
        self.chat_box.clear()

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
            self.topic_label.setText(f"{channel_name}")

    async def on_enter_key(self):
        try:
            user_input = self.text_field.text()

            # Save the entered message to entry_history
            if user_input:
                self.entry_history.append(user_input)

                # Limit the entry_history to the last 10 messages
                if len(self.entry_history) > 10:
                    self.entry_history.pop(0)

                # Reset history_index to the end of entry_history
                self.history_index = len(self.entry_history)

            self.text_field.clear()
            self.scroll_on_channel_click()
            client = self.irc_client
            client.user_send_failed = False
            await client.command_parser(user_input)

            # A line that never reached the server goes back in the box so it can be sent again.
            if client.user_send_failed and user_input:
                client.user_send_failed = False
                if not self.text_field.text():
                    self.text_field.setText(user_input)
                if self.entry_history and self.entry_history[-1] == user_input:
                    self.entry_history.pop()
                    self.history_index = len(self.entry_history)
        except Exception as e:
            logging.error(f"Error in on_enter_key: {e}")

    # Text & Formatting
    def insert_text_widget(self, message):
            """
            Handles messages using the unified BatchDecoderWorker.
            """
            # Use the unified worker, processing in batches or single messages
            worker = BatchDecoderWorker(
                message, 
                self.decoder,
                self.find_urls
            )
            
            # Connect to the 'message_decoded' signal, which provides 2 arguments.
            worker.signals.message_decoded.connect(self.handle_decoded_text)
            
            QThreadPool.globalInstance().start(worker)

    def find_urls(self, text):
        # Use the precompiled regex pattern to find URLs
        urls = self.url_pattern.findall(text)
        return urls

    def handle_decoded_text(self, formatted_text, urls):
        """Handles inserting decoded text and tagging URLs once decoding is finished."""
        self.tag_text(formatted_text)
        self.tag_urls(urls)

    def decoder(self, input_text: str) -> List[Tuple[str, QTextCharFormat]]:
        output = []
        text_buffer = []
        VALID_DIGITS = set('0123456789')

        # Mutable state. Colour and background are now tuples: (Type, Value)
        # Type 0: Reset/Default
        # Type 1: IRC Color Index (0-15)
        # Type 2: ANSI 256-Color Index (0-255)
        # Type 3: ANSI True Color RGB Tuple (R, G, B)
        current_attr = {
            "bold": False,
            "italic": False,
            "underline": False,
            "strikethrough": False,
            "inverse": False,
            "colour": (0, 0),    # (Type, Value) - Default FG (Type 0, Value 0)
            "background": (0, 0) # (Type, Value) - Default BG (Type 0, Value 1)
        }

        def flush():
            if text_buffer:
                try:
                    fmt = self.configure_tag_based_on_attributes(current_attr)
                    output.append(("".join(text_buffer), fmt))
                except Exception as e:
                    logging.error(f"Error creating format during flush: {e}")
                text_buffer.clear()

        def parse_ansi_sgr(start_index: int) -> int:
            # start_index is the index of the '[' character
            i = start_index + 1
            codes = []
            num_buf = []

            # Collect all numerical SGR codes
            while i < len(input_text):
                char = input_text[i]
                if char == 'm': # Sequence Terminator
                    break
                elif char.isdigit():
                    num_buf.append(char)
                elif char == ';' or char == ':':
                    if num_buf:
                        codes.append(int("".join(num_buf)))
                        num_buf.clear()
                i += 1
            
            # Check if the sequence terminated correctly with 'm'
            if i == len(input_text) or input_text[i] != 'm':
                # If not terminated, return the index right after the '[' (start_index + 1)
                # This ensures the partial sequence is treated as literal text.
                return start_index + 1

            # Add the last code if it wasn't followed by a semicolon
            if num_buf:
                codes.append(int("".join(num_buf)))

            # Process SGR codes
            j = 0
            while j < len(codes):
                code = codes[j]
                
                if code == 0: # Reset
                    current_attr.update({
                        "bold": False, "italic": False, "underline": False, "strikethrough": False,
                        "inverse": False, "colour": (0, 0), "background": (0, 0)
                    })
                elif code == 1: current_attr["bold"] = True
                elif code == 3: current_attr["italic"] = True
                elif code == 4: current_attr["underline"] = True
                elif code == 9: current_attr["strikethrough"] = True
                elif code == 7: # Inverse (Reverse)
                    fg, bg = current_attr["colour"], current_attr["background"]
                    current_attr["colour"], current_attr["background"] = bg, fg
                
                # Reset codes (2x means reset X or dim)
                elif code == 22: current_attr["bold"] = False # Reset bold/dim
                elif code == 23: current_attr["italic"] = False # Reset italic
                elif code == 24: current_attr["underline"] = False # Reset underline
                elif code == 29: current_attr["strikethrough"] = False # Reset strikethrough
                elif code == 27: # Reset inverse (un-reverse)
                     # Reversing inverse is complex, better to skip or rely on a new 0 code
                    pass

                # Handle Color Codes (3/4-bit and extended)
                
                # Default Colors
                elif code == 39: current_attr["colour"] = (0, 0)  # Default FG
                elif code == 49: current_attr["background"] = (0, 1) # Default BG
                
                # Basic 3/4-bit Colors
                elif 30 <= code <= 37 or 90 <= code <= 97:
                    current_attr["colour"] = (1, ANSI_TO_IRC_MAP.get(code, 0)) # Type 1 = IRC/Basic
                elif 40 <= code <= 47 or 100 <= code <= 107:
                    current_attr["background"] = (1, ANSI_TO_IRC_MAP.get(code, 1)) # Type 1 = IRC/Basic

                # Extended Colors (256-color or True Color)
                elif code == 38 or code == 48:
                    is_bg = (code == 48)
                    
                    if j + 1 < len(codes):
                        # 256-color (8-bit) format: ...;5;N...
                        if codes[j+1] == 5 and j + 2 < len(codes):
                            color_val = codes[j+2]
                            attr_key = "background" if is_bg else "colour"
                            current_attr[attr_key] = (2, color_val) # Type 2 = 256-color
                            j += 2 # Consume the 5 and the color index
                        
                        # True Color (24-bit RGB) format: ...;2;R;G;B...
                        elif codes[j+1] == 2 and j + 4 <= len(codes): 
                            r, g, b = codes[j+2], codes[j+3], codes[j+4]
                            attr_key = "background" if is_bg else "colour"
                            current_attr[attr_key] = (3, (r, g, b)) # Type 3 = RGB tuple
                            j += 4 # Consume the 2, R, G, and B
                
                j += 1 # Move to the next code

            # Return the index immediately after 'm'
            return i + 1 if i < len(input_text) and input_text[i] == 'm' else i

        c_index = 0
        while c_index < len(input_text):
            c = input_text[c_index]
            
            if c == '\x1b' and c_index + 1 < len(input_text) and input_text[c_index+1] == '[':
                flush()
                # Pass the index of '\x1b' to the parser, it will handle the rest
                c_index = parse_ansi_sgr(c_index + 1)
                continue # Skip the normal c_index += 1 at the end
            
            match c:
                case '\x02':  # Bold
                    flush()
                    current_attr["bold"] = not current_attr["bold"]
                case '\x1D':  # Italic
                    flush()
                    current_attr["italic"] = not current_attr["italic"]
                case '\x1F':  # Underline
                    flush()
                    current_attr["underline"] = not current_attr["underline"]
                case '\x1E':  # Strikethrough
                    flush()
                    current_attr["strikethrough"] = not current_attr["strikethrough"]
                case '\x16':  # Inverse
                    flush()
                    fg, bg = current_attr["colour"], current_attr["background"]
                    current_attr["colour"], current_attr["background"] = bg, fg
                case '\x03':  # Color code (IRC format)
                    flush()
                    c_index += 1
                    num_buf = []
                    fg = bg = None

                    # Only allow standard ASCII digits
                    while c_index < len(input_text) and input_text[c_index] in VALID_DIGITS and len(num_buf) < 2:
                        num_buf.append(input_text[c_index])
                        c_index += 1

                    if num_buf:
                        fg = int("".join(num_buf))
                    if c_index < len(input_text) and input_text[c_index] == ',':
                        c_index += 1
                        num_buf = []
                            
                        # Only allow standard ASCII digits
                        while c_index < len(input_text) and input_text[c_index] in VALID_DIGITS and len(num_buf) < 2:
                            num_buf.append(input_text[c_index])
                            c_index += 1

                        if num_buf:
                            bg = int("".join(num_buf))

                    current_attr["colour"] = (1, fg if fg is not None else 0)
                    
                    if bg is not None:
                        current_attr["background"] = (1, bg) # Type 1 if explicitly set
                    else:
                        current_attr["background"] = (0, 0) # Type 0 if no BG is specified
                        
                    c_index -= 1 
                case '\x0F':  # Reset
                    flush()
                    current_attr = {
                        "bold": False, "italic": False, "underline": False, "strikethrough": False,
                        "inverse": False, "colour": (0, 0), "background": (0, 0) # Reset to Type 0 (Default)
                    }
                case _:
                    text_buffer.append(c)

            c_index += 1

        flush()
        return output

    def tag_text(self, formatted_text):
        temp_cursor = self.chat_box.textCursor()
        temp_cursor.movePosition(QTextCursor.MoveOperation.End)

        for text, char_format in formatted_text:
            try:
                # Insertion happens at the end of the document, 
                # leaving the user's view/selection undisturbed
                temp_cursor.insertText(text, char_format)
            except Exception as e:
                logging.error(f"Error in tag_text: {e}")
        self.insert_and_scroll()

    def configure_tag_based_on_attributes(self, attr: dict) -> QTextCharFormat:
            """
            Configures a QTextCharFormat based on the IRC/ANSI attributes, supporting
            24-bit True Color (Type 3) and ensuring no background is set for defaults.
            """
            try:
                fmt = QTextCharFormat()
                fmt.setFontFamily(self.chat_font_family)
                fmt.setFontPointSize(self.chat_font_size)

                if attr["bold"]:
                    fmt.setFontWeight(QFont.Weight.Bold) 
                if attr["italic"]:
                    fmt.setFontItalic(True)
                if attr["underline"]:
                    fmt.setFontUnderline(True)
                if attr["strikethrough"]:
                    fmt.setFontStrikeOut(True)

                def get_qcolor_from_attr(color_attr: tuple, is_background: bool) -> QColor:
                    color_type, color_value = color_attr

                    # Type 0: Default Color (from ANSI 39 or 49 reset)
                    if color_type == 0:
                        if is_background:
                            # Code 49: Return the actual default background color
                            return QColor(self.window_bg)
                        else:
                            # Code 39: Return the actual default foreground color
                            return QColor(self.window_fg)

                    # Type 1: IRC Color Index (or Mapped 3/4-bit ANSI)
                    if color_type == 1:
                        # IRC index (0-15)
                        irc_code_str = f"{color_value:02d}"
                        default_color = self.window_bg if is_background else self.window_fg 
                        hex_color = self.irc_colors.get(irc_code_str, default_color)
                        return QColor(hex_color)

                    # Type 2: ANSI 256-Color Index (8-bit)
                    if color_type == 2:
                        hex_color = ANSI_256_COLOR_MAP.get(color_value)
                        if hex_color:
                            return QColor(hex_color)
                        return QColor('gray') 

                    # Type 3: ANSI True Color (24-bit RGB)
                    if color_type == 3:
                        # The value is a tuple: (R, G, B)
                        r, g, b = color_value
                        # QColor can be instantiated directly with RGB values (0-255)
                        return QColor(r, g, b)
                    
                    # Fallback in case of an unknown Type (should not happen)
                    return QColor(self.window_bg)

                fg_color_type = attr["colour"][0]
                if fg_color_type != 0:
                    fg_color = get_qcolor_from_attr(attr["colour"], is_background=False)
                    fmt.setForeground(fg_color)
                
                bg_color_type = attr["background"][0]
                
                if bg_color_type != 0:
                    bg_color = get_qcolor_from_attr(attr["background"], is_background=True)
                    fmt.setBackground(bg_color)

                return fmt

            except Exception as e:
                logging.error(f"Error in configure_tag_based_on_attributes: {e}")
                return QTextCharFormat()

    def tag_urls(self, urls, index=0):
            if index < len(urls):
                url = urls[index]
                try:
                    # Prepare the character format for the hyperlink
                    char_format = QTextCharFormat()
                    char_format.setAnchor(True)
                    char_format.setAnchorHref(url)
                    char_format.setForeground(QColor(self.url_color))
                    char_format.setFontUnderline(True)
                    
                    # Loop through the document to find and merge the format
                    cursor = self.chat_box.document().find(url, 0)
                    
                    while not cursor.isNull():
                        # Apply the hyperlink format to the found text
                        cursor.mergeCharFormat(char_format)
                        
                        # Search for the next occurrence
                        cursor = self.chat_box.document().find(url, cursor)

                    # Call the function again for the next URL in the list
                    self.tag_urls(urls, index + 1)

                except Exception as e:
                    logging.error(f"Error in tag_urls: {e}")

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
    def get_mode_symbol(self, mode):
        """Return the symbol corresponding to the IRC mode."""
        return self.irc_client.mode_to_symbol.get(mode, '')

    def get_user_mode(self, user, channel):
        """Retrieve the user's mode for the given channel."""
        channel_modes = self.irc_client.user_modes.get(channel, {})
        user_modes = channel_modes.get(user, set())
        return next(iter(user_modes), None)  # Get the first mode if available, else None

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
                with open(nickname_colors_path_bak, 'w') as file:
                    json.dump(bak_data, file, indent=2)
                #logging.info(f"Updated {nickname_colors_path_bak} with new nicknames.")

        except Exception as e:
            logging.error(f"Failed to update backup file: {e}")

    def save_nickname_colors_bak(self):
        clean_nicks = clean_nicknames(self.nickname_colors)
        nickname_colors_path_bak = os.path.join(G_CONFIG_DIR, 'nickname_colours_bak.json')
        try:
            with open(nickname_colors_path_bak, 'w') as file:
                json.dump(clean_nicks, file, indent=2)
        except Exception as e:
            logging.error(f"An unexpected error occurred while saving nickname colors bak: {e}. Unable to save nickname colors.")

    def save_nickname_colors(self):
        clean_nicks = clean_nicknames(self.nickname_colors)
        nickname_colors_path = os.path.join(G_CONFIG_DIR, 'nickname_colours.json')
        
        try:
            with open(nickname_colors_path, 'w') as file:
                json.dump(clean_nicks, file, indent=2)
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
