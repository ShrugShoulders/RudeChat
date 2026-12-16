#!/usr/bin/env python3
"""A row of buttons under the entry box for bold, italic, underline, strike-through, inverse, colour and clear."""
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtWidgets import QHBoxLayout, QToolButton, QWidget

from rudechat4.Util.format_codes import BOLD, ITALIC, UNDERLINE, STRIKE, INVERSE


class RudeFormatBar(QWidget):
    """Buttons that act on ``entry``. They never take focus, so the selection in the box stays as it is."""

    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.entry = entry
        entry.format_bar = self
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.buttons = {}
        for key, text, tip, action in (
                ("bold", "B", "Bold", lambda: entry.apply_irc_format(BOLD)),
                ("italic", "I", "Italic", lambda: entry.apply_irc_format(ITALIC)),
                ("underline", "U", "Underline", lambda: entry.apply_irc_format(UNDERLINE)),
                ("strike", "S", "Strike-through", lambda: entry.apply_irc_format(STRIKE)),
                ("inverse", "⇄", "Inverse (swap text and background colours)", lambda: entry.apply_irc_format(INVERSE)),
                ("color", "Colour ▾", "Text and background colours", self.open_picker),
                ("last", "↻", "Use the last colour again", lambda: entry.apply_last_color()),
                ("clear", "✕", "Clear formatting from the selection, or the whole line", lambda: entry.clear_formatting())):
            button = self.make_button(text, tip, action)
            if key == "bold":
                self.set_font(button, bold=True)
            elif key == "italic":
                self.set_font(button, italic=True)
            elif key == "underline":
                self.set_font(button, underline=True)
            elif key == "strike":
                self.set_font(button, strike=True)
            self.buttons[key] = button
            row.addWidget(button)
        row.addStretch(1)

    def make_button(self, text, tip, action):
        button = QToolButton(self)
        button.setText(text)
        button.setToolTip(tip)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(lambda checked=False: action())
        return button

    @staticmethod
    def set_font(button, bold=False, italic=False, underline=False, strike=False):
        font = button.font()
        font.setBold(bold)
        font.setItalic(italic)
        font.setUnderline(underline)
        font.setStrikeOut(strike)
        button.setFont(font)

    def open_picker(self):
        button = self.buttons["color"]
        self.entry.show_color_picker(QRect(button.mapToGlobal(button.rect().topLeft()), button.size()))
