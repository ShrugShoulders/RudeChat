#!/usr/bin/env python3
import logging

from PyQt6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, Qt
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QShortcut, QTextCursor
from PyQt6.QtWidgets import (QWidget, 
    QAbstractItemView, QAbstractScrollArea, QHBoxLayout, QLabel, QListView, QPushButton,
    QSizePolicy, QToolButton, QVBoxLayout,
)

from rudechat4.GUI.gui_entry import EntryMixin  # Only holds_secret is used
from rudechat4.GUI.gui_theme import entry_style
from rudechat4.Components.rude_format_bar import RudeFormatBar
from rudechat4.Components.rude_input_filters import ArrowKeyEventFilter, TabEventFilter
from rudechat4.Components.rude_message_entry import RudeMessageEntry
from rudechat4.Components.rude_splitter import RudeSplitter
from rudechat4.Components.rude_text_browser import RudeTextBrowser
from rudechat4.Components.rude_topic_label import RudeTopicLabel
from rudechat4.Components.rude_user_list_widget import RudeUserListWidget
from rudechat4.Util.background import spawn
from rudechat4.Util.fonts import css_family, css_style
from rudechat4.Util.format_codes import shorthand_to_codes
from rudechat4.Util.rude_formatter import RudeFormatter, restyle_font
from rudechat4.global_variables import ICON_FILE

def pop_out_title(channel, server_name):
    """What a pop-out or pane is headed: two networks can both have a #chat."""
    return f"{channel} ({server_name})"

class EnterFilter(QObject):
    def __init__(self, gui):
        super().__init__()
        self.gui = gui

    def eventFilter(self, obj, event):
        if hasattr(self.gui, 'input'):
            if obj == self.gui.input and event.type() == QEvent.Type.KeyPress:
                if event.key() in [Qt.Key.Key_Enter, Qt.Key.Key_Return]:
                    if self.gui.input.emoji_popup_active() and self.gui.input._suggest.navigated:
                        return False  # The entry takes the emoji picked in the list
                    self.gui.insert_and_send_message()  # Handle Enter key press
                    return True  
        return super().eventFilter(obj, event)  # Let other events pass normally

class RudePopout(QObject):
    def __init__(self):
        super().__init__()
        self.parentGui = None
        self.channel = None
        self.server_name = None  # Set by RudeGui.open_pop_out_window
        self.irc_client = None  # The client this pop-out belongs to. Set by RudeGui.open_pop_out_window before setupUi
        self.form = None
        self.history_index = 0
        self.entry_history = []
        self._formatter = None
        self.docked = False  # True for a pane inside the main window (a split), False for a window of its own

    def setupUi(self, Form):
        Form.setWindowIcon(QIcon(ICON_FILE))
        # === Main Window Setup ===
        if self.parentGui.log_on:
            logging.info("Setting up UI components")

        # === Main Horizontal Layout (Chat + Sidebar) ===
        self.horizontalLayout = QHBoxLayout(Form)
        self.horizontalLayout.setObjectName("horizontalLayout")

        # ===============================
        #       LEFT: CHAT AREA
        # ===============================
        self.content = QVBoxLayout()
        self.content.setSpacing(5)
        self.content.setObjectName("content")

        # --- Chat Area (Topic Label + Text Display) ---
        self.chat_area = QVBoxLayout()
        self.chat_area.setSpacing(5)
        self.chat_area.setObjectName("chat_area")

        # * Topic label (appears above the chat log) *
        self.topic_label = RudeTopicLabel(parent=Form)
        sizePolicy = QSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred
        )
        sizePolicy.setHeightForWidth(self.topic_label.sizePolicy().hasHeightForWidth())
        self.topic_label.setSizePolicy(sizePolicy)
        self.topic_label.setObjectName("topic_label")
        self.topic_label.set_link_color(self.parentGui.url_color)
        self.chat_area.addWidget(self.topic_label)

        # * Chat display area (read-only text browser) *
        self.display_text = RudeTextBrowser(parent=Form)
        self.display_text.setObjectName("display_text")
        self.display_text.channelClicked.connect(self.join_clicked_channel)
        self.topic_label.chantypes = lambda: self.irc_client.chantypes
        self.topic_label.channelClicked.connect(self.join_clicked_channel)
        self.chat_area.addWidget(self.display_text)

        # Add chat area to the content layout
        self.content.addLayout(self.chat_area)

        # --- Input field for typing messages ---
        self.text_input = QHBoxLayout()
        self.text_input.setSpacing(5)
        self.text_input.setObjectName("text_input")

        # * Message entry with spell check *
        self.input = RudeMessageEntry(
            Form, spell_enabled=self.parentGui.spellcheck_enabled, spell_language=self.parentGui.spellcheck_language,
            nick_provider=self.spellcheck_nicknames, format_shortcuts=self.parentGui.shortcut_keys)
        self.input.setFrame(not self.docked)  # A pane's entry is framed like the main window's, which has no frame
        sizePolicy = QSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred
        )
        sizePolicy.setHeightForWidth(self.input.sizePolicy().hasHeightForWidth())
        self.input.setSizePolicy(sizePolicy)
        self.input.setObjectName("input_field")
        self.text_input.addWidget(self.input)
        self.display_text.plainClicked.connect(lambda: self.input.setFocus())
        self.format_bar = RudeFormatBar(self.input, Form)
        self.input.set_preview_enabled(self.parentGui.format_preview_enabled)
        self.input.set_emoji_suggestions(self.parentGui.emoji_autocomplete_enabled)
        self.input.set_preview_colors(self.parentGui.entry_fg, self.parentGui.entry_bg)
        self.format_bar.setVisible(self.parentGui.format_bar_enabled)
        # The main window's shortcuts don't reach this window, so it needs its own to show or hide the bar.
        self.bar_shortcut = QShortcut(Form)
        self.bar_shortcut.activated.connect(lambda: self.parentGui.toggle_format_bar())
        self.set_bar_shortcut(self.parentGui.shortcut_keys.get('toggle_format_bar', ''))

        # Add text input field to the content layout
        self.content.addWidget(self.format_bar)
        self.content.addLayout(self.text_input)

        # The chat on one side and the user list on the other, with a divider that can be dragged
        self.chat_pane = QWidget(Form)
        self.content.setContentsMargins(0, 0, 0, 0)
        self.chat_pane.setLayout(self.content)

        if self.docked:
            # A pane has no title bar of its own. Its name and a Close button share the topic's row, so the
            # chat and entry box line up with the main window's, which has no extra row above them.
            self.horizontalLayout.setContentsMargins(0, 0, 0, 0)  # The main window's chat pane has none either
            self.dock_title = QLabel(pop_out_title(self.channel, self.server_name), Form)
            self.dock_title.setTextFormat(Qt.TextFormat.PlainText)  # A nickname comes from the network
            self.dock_close = QToolButton(Form)
            self.dock_close.setText("\u2715")
            self.dock_close.setAutoRaise(True)
            self.dock_close.setToolTip("Close this pane and show the channel in the main chat again")
            self.dock_close.clicked.connect(self.pop_in_window)
            self.chat_area.removeWidget(self.topic_label)
            row = QHBoxLayout()
            row.setSpacing(5)
            row.addWidget(self.dock_title)
            row.addWidget(self.topic_label, 1)
            row.addWidget(self.dock_close)
            self.chat_area.insertLayout(0, row)

        # ===============================
        #       RIGHT: SIDEBAR
        # ===============================
        self.side_pane = QWidget(Form)
        self.sidebar = QVBoxLayout(self.side_pane)
        self.sidebar.setContentsMargins(0, 0, 0, 0)
        self.sidebar.setSpacing(5)
        self.sidebar.setObjectName("sidebar")

        # --- Sidebar layout for user list + button ---
        self.users_selector = QVBoxLayout()
        self.users_selector.setSpacing(5)
        self.users_selector.setObjectName("users_selector")

        # * Label above user list *
        self.user_label = QLabel(parent=Form)
        sizePolicy = QSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Preferred
        )
        sizePolicy.setHeightForWidth(self.user_label.sizePolicy().hasHeightForWidth())
        self.user_label.setSizePolicy(sizePolicy)
        self.user_label.setObjectName("user_label")
        self.users_selector.addWidget(self.user_label)

        # * List of users (clickable items) *
        self.user_list = RudeUserListWidget(parent=Form, client=self.irc_client, channel=self.channel,
                                            fixed_width=False, gui=self.parentGui)
        sizePolicy = QSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Expanding
        )
        sizePolicy.setHeightForWidth(self.user_list.sizePolicy().hasHeightForWidth())
        self.user_list.setSizePolicy(sizePolicy)
        self.user_list.setMouseTracking(True)
        self.user_list.setAutoFillBackground(True)
        self.user_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.user_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.user_list.setItemAlignment(Qt.AlignmentFlag.AlignLeading)
        self.user_list.setObjectName("user_list")

        self.users_selector.addWidget(self.user_list)

        # * Button under user list (e.g. to "Pop In" the window) *
        self.pushButton = QPushButton(parent=Form)
        self.pushButton.setObjectName("pushButton")
        self.users_selector.addWidget(self.pushButton)

        # Add user-related widgets to the sidebar
        self.sidebar.addLayout(self.users_selector)
        self.sidebar.setStretch(0, 2)

        self.splitter = RudeSplitter(Qt.Orientation.Horizontal,
                                     pixels=self.parentGui.popout_width or self.user_list.list_width())
        self.splitter.addWidget(self.chat_pane)
        self.splitter.addWidget(self.side_pane)
        self.horizontalLayout.addWidget(self.splitter)
        self.splitter.dragged.connect(self.pane_dragged)
        self.user_list.width_changed.connect(self.follow_list_font)
        # Like the formatting buttons, the side pane needs a shortcut of this window's own
        self.side_shortcut = QShortcut(Form)
        self.side_shortcut.activated.connect(lambda: self.parentGui.toggle_side_pane())
        self.set_side_shortcut(self.parentGui.shortcut_keys.get('toggle_side_pane', ''))
        self.apply_layout()

        # ===============================
        #       SET WINDOW TEXTS
        # ===============================
        self.retranslateUi(Form)
        QMetaObject.connectSlotsByName(Form)

        self.enter_filter = EnterFilter(self)
        self.input.installEventFilter(self.enter_filter)
        self.tab_filter = TabEventFilter(
            self.input, self.user_list,
            get_client=lambda: self.irc_client, get_terminator=lambda: self.parentGui.tab_complete_terminator)
        self.input.installEventFilter(self.tab_filter)
        self.arrow_key_filter = ArrowKeyEventFilter(self.input, lambda: self.show_previous_entry(), lambda: self.show_next_entry())
        self.input.installEventFilter(self.arrow_key_filter)
        if self.parentGui.log_on:
            logging.info("UI setup complete")

    def set_bar_shortcut(self, key):
        """Use ``key`` to show or hide the formatting buttons from this window. An empty key turns it off."""
        # A pane is part of the main window, whose own shortcut covers it. A second claim would stop both.
        self.bar_shortcut.setKey(QKeySequence('' if self.docked else key))

    def set_side_shortcut(self, key):
        """Use ``key`` to show or hide the user list from this window. An empty key turns it off."""
        self.side_shortcut.setKey(QKeySequence('' if self.docked else key))

    def apply_layout(self):
        """Follow the main window's layout. A pop-out has one list, so split puts it on the right."""
        place = self.parentGui.side_pane_place
        side = 0 if place == 'left' else 1
        if self.splitter.indexOf(self.side_pane) != side:
            self.splitter.insertWidget(side, self.side_pane)
        self.splitter.held = side
        self.side_pane.setVisible(place != 'hidden' and not self.docked)  # A pane gives its room to the chat
        self.splitter.apply()
        self.topic_label.setVisible(self.parentGui.show_topic)

    def pane_dragged(self):
        self.parentGui.popout_width = self.splitter.pixels
        self.parentGui.layout_save_timer.start()

    def follow_list_font(self, width):
        if not self.parentGui.popout_width:
            self.splitter.pixels = width
            self.splitter.apply()

    def spellcheck_nicknames(self):
        """Return this pop-out's nicknames, without mode prefixes, so spell check skips them."""
        try:
            prefixes = ''.join(self.irc_client.mode_values)
        except AttributeError:
            prefixes = '~&@%+!.'
        return [self.user_list.item(i).text().lstrip(prefixes) for i in range(self.user_list.count())]

    def set_theme(self, Form):
        """Give this window the colours and fonts the main window has, piece for piece as ``RudeGui.set_gui_theme`` does."""
        g = self.parentGui
        label_font = (f"font-family: {css_family(g.window_font_family)}; font-size: {g.window_font_size}px; "
                      f"{css_style(getattr(g, 'window_font_style', ''))}")
        label_style = f"color: {g.window_fg}; background-color: {g.window_bg}; {label_font}"
        self.topic_label.setStyleSheet(label_style)
        self.topic_label.set_link_color(g.url_color)
        self.user_label.setStyleSheet(label_style)
        if getattr(self, 'docked', False):
            self.dock_title.setStyleSheet(label_style)
        self.display_text.setStyleSheet(f"""
            color: {g.chat_fg};
            background-color: {g.chat_bg};
            font-family: {css_family(g.chat_font_family)};
            font-size: {g.chat_font_size}px;
            {css_style(getattr(g, 'chat_font_style', ''))}
        """)

        # The message entry, like the main window's
        self.input.setStyleSheet(entry_style(g.entry_fg, g.entry_bg, g.entry_selected_bg, g.entry_font_family,
                                             g.entry_font_size, getattr(g, 'entry_font_style', '')))
        self.input.set_preview_colors(g.entry_fg, g.entry_bg)

        # Apply User List Theme
        self.user_list.setStyleSheet(f"""
            color: {g.list_user_fg};
            background-color: {g.list_bg};
            font-family: {css_family(g.list_font_family)};
            font-size: {g.list_font_size}px;
            {css_style(getattr(g, 'list_font_style', ''))}
        """)

        # The window itself (what the main window's ``master`` has), the Pop In button and the scroll bars
        Form.setStyleSheet(f"""
            QWidget {{
                color: {g.window_fg};
                background-color: {g.window_bg};
            }}

            QSplitter::handle {{
                background: transparent;
                image: none;
            }}

            QSplitter::handle:hover {{
                background: {g.scrollbar_bg};
            }}

            QPushButton {{
                color: {g.entry_fg};
                background-color: {g.entry_bg};
                border: 1px solid {g.window_fg};
                border-radius: 3px;
                padding: 3px 10px;
            }}

            QScrollBar:vertical {{
                border: none;
                background: {g.scrollbar_bg };
                width: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:vertical {{
                background: {g.scrollbar_bg };
                min-height: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: none;
                border: none;
            }}

            QScrollBar:horizontal {{
                border: none;
                background: {g.scrollbar_bg };
                height: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:horizontal {{
                background: {g.scrollbar_bg };
                min-width: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                background: none;
                border: none;
            }}

        """)

    def fit_dock_row(self):
        """Make the Close button as tall as a line of the topic, so the pane's chat starts where the main chat does."""
        if self.docked:
            height = self.topic_label.fontMetrics().height()
            self.dock_close.setFixedSize(height + 6, height)

    def apply_font_change(self):
        """The font or colour settings changed. Restyle this window, and the text already in it."""
        self.set_theme(self.form)
        if getattr(self, 'docked', False):
            self.fit_dock_row()
        restyle_font(self.display_text, self.parentGui.chat_font_family, self.parentGui.chat_font_size,
                     getattr(self.parentGui, 'chat_font_style', ''))

    def retranslateUi(self, Form): 
        _translate = QCoreApplication.translate
        self.form = Form
        self.form.closeEvent = self.handle_close_event

        # Topic header
        self.topic_label.setWordWrap(True)
        self.topic_label.setText(_translate("Form", "Topic: "))
        if self.parentGui.log_on:
            logging.debug("Topic label set")

        # Sidebar label
        self.user_label.setText(_translate("Form", "Users (0)"))
        if self.parentGui.log_on:
            logging.debug("User label set")

        # Button text
        self.pushButton.setText(_translate("Form", "Pop In"))
        self.pushButton.clicked.connect(self.pop_in_window)
        self.input.setFocus()
        self.set_theme(Form)
        self.fit_dock_row()
        self.load_channel_messages()
        self.load_user_list()
        self.set_topic()

        if self.parentGui.log_on:
            logging.info(f"channel and parent is set to: {self.channel} & {self.parentGui}")

    def handle_close_event(self, event):
        self.pop_in_window()
        event.accept()

    def pop_in_window(self):
        if self.docked:
            if self.parentGui.listed_pane is self:
                self.parentGui.show_users_of(None)  # Takes the list back, so it goes with the pane
            self.form.hide()
            self.form.setParent(None)  # Out of the main window's splitter
            self.form.deleteLater()
        else:
            self.form.close()
        self.parentGui.remove_from_pop_out_dict(self.channel, self.server_name)
        # Only touch the visible lists when this pop-out's server is the one on screen.
        if self.parentGui.irc_client is self.irc_client:
            self.irc_client.update_gui_channel_list()
            if not self.docked:  # Closing a pane leaves the main view where it is
                self.parentGui.pop_out_return(self.channel)

    def insert_and_scroll(self):
        self.display_text.moveCursor(QTextCursor.MoveOperation.End)
        bar = self.display_text.verticalScrollBar()
        bar.setValue(bar.maximum())  # Moving the cursor alone stops short, by the margin under the text

    def join_clicked_channel(self, channel):
        """Run /join on this window's server for a channel name the user clicked."""
        client = self.irc_client
        spawn(client.join_then_show(channel), name="join_clicked_channel", loop=client.loop)

    @property
    def formatter(self):
        """The shared formatter, reading fonts and colours from the main window."""
        if self._formatter is None:
            self._formatter = RudeFormatter(self.parentGui, client=self.irc_client)
        return self._formatter

    def insert_text(self, message):
        # Looked at before the line is added: a long one would put the old bottom far above the new one.
        bar = self.display_text.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 20 and not self.display_text.textCursor().hasSelection()
        self.tag_text(self.formatter.decode_message(message + "\n"))
        if follow:
            self.insert_and_scroll()

    def tag_text(self, formatted_text):
        cursor = self.display_text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)  # Always append, wherever the user last clicked
        with self.display_text.keeping_place():
            cursor.beginEditBlock()  # One layout pass for all the runs of a line
            try:
                for text, char_format in formatted_text:
                    try:
                        cursor.insertText(text, char_format)
                    except Exception as e:
                        logging.error(f"Error in tag_text: {e}")
            finally:
                cursor.endEditBlock()

    def redraw(self):
        """Draw the chat again from the history, after what it shows has changed."""
        self.display_text.clear()
        self.load_channel_messages(800)

    def load_channel_messages(self, count=150):
        try:
            messages = self.irc_client.channel_messages[self.irc_client.server][self.channel]
            for message in self.irc_client.visible_lines(messages)[-count:]:
                cleaned_message = message.rstrip("\r\n")
                self.insert_text(f"{cleaned_message}")
        except Exception as e:
            logging.error(f"Unable to load pop out messages: {e}")

    def set_topic(self):
        try:
            topic = self.parentGui.channel_topics[self.irc_client.server_name][self.channel]
            if topic:
                self.topic_label.setText(str(topic))
        except Exception as e:
            logging.error(f"Error setting topic: {e}")
            # A pane shows the name beside the topic already, so it only says there is no topic
            self.topic_label.setText("Topic: N/A" if getattr(self, "docked", False) else str(self.channel), link_channels=False)
            return

    def insert_and_send_message(self):
        """Send what is in the box. Pasted text with line breaks goes out one line at a time."""
        lines = self.input.lines()
        if len(lines) > 1:
            self.input.clear()
            for number, line in enumerate(lines):
                self.input.setText(line)
                self.send_one_line()
                if self.input.text():  # Not sent (not connected): keep it and the lines after it.
                    self.input.setText("\n".join(lines[number:]))
                    break
            return
        self.send_one_line()

    def send_one_line(self):
        try:
            # Only spaces and tabs are trimmed: Python counts the italic, underline and reverse codes as
            # whitespace too, so a bare strip() would take them off the ends.
            text = self.input.text().strip(" \t")
            if not text.strip():
                return
            if self.parentGui.format_shorthand_enabled:
                text = shorthand_to_codes(text)

            args = text[1:].split() if text.startswith("/") else []

            # Plain text and /me need a connection. Keep the typed text so it can be sent after reconnecting.
            if self.irc_client.writer is None and (not args or args[0].lower() == "me"):
                self.insert_text("Not connected. Message not sent.")
                return

            if args:  # A bare "/" has no command, so it falls through and is sent as text.
                match args[0].lower():
                    case "mac":
                        spawn(self.send_or_put_back(text, self.irc_client.handle_pop_out_mac_command(args, self.channel)),
                              loop=self.irc_client.loop)
                        self.input.clear()
                        return
                    case _:
                        # Every other slash command goes through the same parser as the main window.
                        self.spawn_line(text)
                        self.input.clear()
                        self.save_entry_history(text)
                        return

            # Plain text goes through the same path as the main window: colour-code escaping, pronoun
            # replacement, 420 character chunking, the echo, saved history and logging.
            self.spawn_line(text)
            self.input.clear()
            self.save_entry_history(text)
        except Exception as e:
            logging.error(f"Exception in insert_and_send_message: {e}")

    def spawn_line(self, text):
        line = self.irc_client.command_parser(text, pop_out=(self.channel, self))
        spawn(self.send_or_put_back(text, line), loop=self.irc_client.loop)

    put_back = ""  # Unsent text this window last returned to the box

    async def send_or_put_back(self, text, sending):
        """Run ``sending``, and put ``text`` back in the box if it never reached the server, as the main window does."""
        client = self.irc_client
        client.user_send_failed = False
        await sending
        if not getattr(client, "user_send_failed", False):  # Read before anything else can run
            return
        client.user_send_failed = False
        try:
            typed = self.input.text()
            if typed and typed != self.put_back:
                return  # Something new has been typed since. It is not written over.
            self.put_back = f"{typed}\n{text}" if typed else text  # Pasted lines come back one after another
            self.input.setText(self.put_back)
        except RuntimeError:  # The window has closed
            pass

    def show_previous_entry(self):
        if self.history_index > 0:
            self.history_index -= 1
            self.input.setText(self.entry_history[self.history_index])

    def show_next_entry(self):
        if self.history_index < len(self.entry_history) - 1:
            self.history_index += 1
            self.input.setText(self.entry_history[self.history_index])
        elif self.history_index == len(self.entry_history) - 1:
            self.history_index += 1
            self.input.clear()

    def save_entry_history(self, text):
        try:
            # Save the entered message to entry_history
            if text and not EntryMixin.holds_secret(text):
                self.entry_history.append(text)

                # Limit the entry_history to the last 10 messages
                if len(self.entry_history) > 10:
                    self.entry_history.pop(0)

                # Reset history_index to the end of entry_history
                self.history_index = len(self.entry_history)
        except Exception as e:
            logging.error(f"Error in save_entry_history: {e}")

    def load_user_list(self):
        for user in self.irc_client.channel_users.get(self.channel, []):
            self.user_list.addItem(user)

        self.update_user_label()
        self.highlight_away_users()

    def update_user_label(self):
        num_users = self.user_list.count()
        self.user_label.setText(f"Users ({num_users})")

    def update_gui_user_list(self, channel):
        self.user_list.clear()

        for user in self.irc_client.channel_users.get(self.channel, []):
            self.user_list.addItem(user)

        self.highlight_away_users()
        if self.docked and self.parentGui.listed_pane is self:  # Its list is in the main window's side pane
            self.parentGui.update_users_label()

    def highlight_away_users(self):
        try:
            # Loop through the items in the user_selector_list
            for index in range(self.user_list.count()):
                # Get the user from the listbox
                user_item = self.user_list.item(index)
                if not user_item:
                    continue  # If the item is not found, skip it

                # Get the user name
                user = user_item.text()
                modes_to_strip = ''.join(self.irc_client.mode_values)
                strip_user = user.lstrip(modes_to_strip)

                # Check if the user is in the away_users_dict
                if strip_user in self.irc_client.away_users_dict:
                    # Change the foreground color 
                    user_item.setForeground(QColor(self.parentGui.list_user_away_fg))
                else:
                    # Reset the foreground color 
                    user_item.setForeground(QColor(self.parentGui.list_user_fg))

            # Update the UI to reflect changes
            self.user_list.update()

        except Exception as e:
            logging.error(f"Exception in highlight_away_users: {e}")
