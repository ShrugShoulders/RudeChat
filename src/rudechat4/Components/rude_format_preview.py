#!/usr/bin/env python3
"""Shows IRC colour and format codes in the entry box as they will look in the chat."""
from PyQt6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from rudechat4.Util.format_codes import scan
from rudechat4.Util.rude_formatter import IRC_COLORS


class RudeFormatPreview(QSyntaxHighlighter):
    """Colours, bolds, italics and so on the text a code applies to, and dims the code itself.

    It changes only how the text is drawn. The text, and what is sent, is not touched.
    """
    DIM = "#7f7f7f"

    def __init__(self, document, foreground="#ffffff", background="#000000"):
        super().__init__(document)
        self.foreground = foreground
        self.background = background

    def set_base_colors(self, foreground, background):
        """The entry's own colours, which inverse and the default colour 99 stand for."""
        self.foreground, self.background = foreground, background
        self.rehighlight()

    @staticmethod
    def hex_for(number):
        return IRC_COLORS.get(f"{number:02d}") if number is not None else None

    def format_for(self, state, is_code):
        fmt = QTextCharFormat()
        if is_code:
            fmt.setForeground(QColor(self.DIM))
            return fmt
        if state["bold"]:
            fmt.setFontWeight(QFont.Weight.Bold)
        fmt.setFontItalic(state["italic"])
        fmt.setFontUnderline(state["underline"])
        fmt.setFontStrikeOut(state["strike"])
        fg, bg = self.hex_for(state["fg"]), self.hex_for(state["bg"])
        if state["inverse"]:
            fg, bg = fg or self.background, bg or self.foreground
        if fg:
            fmt.setForeground(QColor(fg))
        if bg:
            fmt.setBackground(QColor(bg))
        return fmt

    def highlightBlock(self, text):
        # Qt counts UTF-16 units, Python counts characters. An emoji is two units to Qt.
        units = [0]
        for char in text:
            units.append(units[-1] + (2 if ord(char) > 0xFFFF else 1))
        for start, end, is_code, state in scan(text):
            if not is_code and not any((state["bold"], state["italic"], state["underline"], state["strike"],
                                        state["inverse"], state["fg"] is not None, state["bg"] is not None)):
                continue
            self.setFormat(units[start], units[end] - units[start], self.format_for(state, is_code))
