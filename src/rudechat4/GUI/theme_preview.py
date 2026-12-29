"""A small made-up chat window that shows what the Appearance fields would look like once saved.

Its style sheets are the ones the real window uses (``gui_theme``), so the two can't drift apart. A value still
being typed, such as half a colour, is ignored until it is one. Only colour names and numbers read by Qt reach the
style sheets and the sample text.
"""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QFrame, QGridLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QTextBrowser,
                             QWidget)

from rudechat4.GUI.gui_theme import entry_style, scrollbar_style, selection_style, text_style
from rudechat4.Util import themes
from rudechat4.Util.config_values import parse_font_style
from rudechat4.Util.server_defaults import server_default

FONT_SIZES = (6, 24)  # Larger fonts are shown at the top size, so the pane keeps its shape


class ThemePreview(QFrame):
    def __init__(self):
        super().__init__()
        self.colours = {option: value for (_section, option), value in next(iter(themes.THEMES.values())).items()}
        self.fonts = {name: ("", 11, "") for name in ("window", "chat", "entry", "list")}

        self.channels, self.users = QListWidget(), QListWidget()
        self.topic, self.users_label = QLabel(), QLabel("Users (3)")
        self.chat, self.entry = QTextBrowser(), QLineEdit("Type a message, with some of it selected")
        self.entry.setReadOnly(True)
        # Qt drops the selection when the window first comes up, so it is put back.
        self.reselect = QTimer(self)
        self.reselect.setSingleShot(True)
        self.reselect.timeout.connect(self.select_sample)
        self.entry.selectionChanged.connect(lambda: self.entry.hasSelectedText() or self.reselect.start(0))
        self.chat.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        for widget in (self.channels, self.users, self.chat, self.entry):
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.body = QWidget()  # Carries the window colour behind the labels and gaps
        self.body.setObjectName("themePreview")
        grid = QGridLayout(self.body)
        grid.addWidget(self.channels, 0, 0, 3, 1)
        grid.addWidget(self.topic, 0, 1)
        grid.addWidget(self.chat, 1, 1)
        grid.addWidget(self.entry, 2, 1)
        grid.addWidget(self.users_label, 0, 2)
        grid.addWidget(self.users, 1, 2, 2, 1)
        grid.setColumnStretch(1, 1)
        self.channels.setFixedWidth(120)
        self.users.setFixedWidth(110)

        outer = QGridLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.body)
        self.setFixedHeight(210)
        self.show_values({})

    def read(self, values):
        """Take the usable colours and fonts from ``{(section, option): text}``."""
        for (_section, option), value in values.items():
            if option in self.colours and QColor(value.strip()).isValid():
                self.colours[option] = QColor(value.strip()).name()
        options = {option: value for (_section, option), value in values.items()}
        for name, (family, size, style) in self.fonts.items():
            family = options.get(f"{name}_font_family", family)
            style = " ".join(parse_font_style(options.get(f"{name}_font_style", style))[0])  # Half a word is ignored quietly
            try:
                size = max(FONT_SIZES[0], min(FONT_SIZES[1], int(options.get(f"{name}_font_size", size))))
            except ValueError:
                pass
            self.fonts[name] = (family, size, style)

    def select_sample(self):
        self.entry.setSelection(0, 14)

    def show_values(self, values):
        self.read(values)
        c, fonts = self.colours, self.fonts
        self.body.setStyleSheet(f"QWidget#themePreview {{ background-color: {c['window_bg']}; }}"
                                + scrollbar_style(c["scrollbar_bg"]))
        label = text_style(c["window_fg"], c["window_bg"], *fonts["window"])
        self.topic.setStyleSheet(label)
        self.users_label.setStyleSheet(label)
        self.topic.setText(f'Welcome to #rudechat <a style="color: {c["url_color"]}" href="#">example.org</a>')
        self.chat.setStyleSheet(text_style(c["chat_fg"], c["chat_bg"], *fonts["chat"]))
        self.entry.setStyleSheet(entry_style(c["entry_fg"], c["entry_bg"], c["entry_selected_bg"], *fonts["entry"]))
        self.select_sample()
        self.channels.setStyleSheet(
            text_style(c["list_channel_fg"], c["list_bg"], *fonts["list"])
            + selection_style(c["list_bg"], c["list_channel_current_bg"], c["list_channel_fg"]))
        self.users.setStyleSheet(text_style(c["list_user_fg"], c["list_bg"], *fonts["list"]))
        self.fill_lists()
        self.fill_chat()

    def fill_lists(self):
        c = self.colours
        rows = (("Libera", c["list_server_fg"], None),
                ("  #rudechat", c["list_channel_fg"], c["list_channel_current_bg"]),
                ("  #python", c["list_channel_fg"], server_default("activity_note_color")),
                ("  #linux", c["list_channel_fg"], server_default("mention_note_color")),
                ("  #detached", c["list_channel_needwho_fg"], None))
        self.channels.clear()
        for text, fg, bg in rows:
            item = QListWidgetItem(text)
            item.setForeground(QColor(fg))
            if bg and QColor(bg).isValid():
                item.setBackground(QBrush(QColor(bg)))
            self.channels.addItem(item)
        self.users.clear()
        for text, fg in (("@alice", c["list_user_fg"]), ("+bob", c["list_user_fg"]),
                         ("carol", c["list_user_away_fg"])):
            item = QListWidgetItem(text)
            item.setForeground(QColor(fg))
            self.users.addItem(item)

    def fill_chat(self):
        c = self.colours

        def nick(name, colour):
            return f'<span style="color: {themes.readable_colour(colour, c["chat_bg"]).name()}">{name}</span>'

        alice, bob, me = nick("alice", "#ff79c6"), nick("bob", "#ffd166"), nick("you", c["main_nickname_color"])
        self.chat.setHtml("<br>".join((
            f"[12:00:01] &lt;@{alice}&gt; morning all",
            f"[12:00:09] &lt;+{bob}&gt; {me}: did you see the new theme?",
            f'[12:00:30] &lt;{me}&gt; yes, notes at <a style="color: {c["url_color"]}" href="#">example.org/notes</a>',
            f"[12:00:41] * {alice} waves")))
