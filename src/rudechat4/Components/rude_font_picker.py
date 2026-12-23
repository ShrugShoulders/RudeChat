#!/usr/bin/env python3
"""A button that shows a font setting and changes it in Qt's font dialog."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QDialog, QFontDialog, QLineEdit, QPushButton

from rudechat4.Util.digits import is_digits
from rudechat4.Util.config_values import FONT_SIZE_RANGE
from rudechat4.Util.fonts import apply_style, css_family, plain_family, style_of, usable_family


class RudeFontPicker(QPushButton):
    """The family, and the size and style when the dialog is accepted.

    The size and the style are the fields beside it: ``current_size`` and ``current_style`` say what they hold,
    and ``sizeChosen`` and ``styleChosen`` say what the dialog chose. The style is words from ``FONT_STYLES``,
    such as ``bold italic``: the dialog's weight and slant, and its underline and strikeout effects.

    A list of the installed fonts is made only when the dialog is opened. A drop-down had to make one each time
    the settings were shown, which was slow on computers with many fonts.
    """

    familyChanged = pyqtSignal(str)
    sizeChosen = pyqtSignal(int)
    styleChosen = pyqtSignal(str)

    def __init__(self, parent, current, current_size=lambda: None, current_style=lambda: None):
        """A saved font that isn't usable here shows as the font drawn in its place."""
        super().__init__(parent)
        self.setAutoDefault(False)  # Enter in a field must not open the dialog
        self.family = ""
        self.current_size = current_size
        self.current_style = current_style
        self.setCurrentText(usable_family(current))
        self.clicked.connect(lambda _=False: self.choose())

    def currentText(self):
        return self.family

    def setCurrentText(self, family):
        if family != self.family:
            self.family = family
            self.setText(family.replace("&", "&&"))  # A lone & would mark a keyboard shortcut
            self.familyChanged.emit(family)

    def size_now(self):
        """The size field's value, or 12 while it holds something that isn't a size."""
        low, high = FONT_SIZE_RANGE
        text = str(self.current_size() or "").strip()
        return int(text) if is_digits(text) and low <= int(text) <= high else 12

    def dialog(self):
        """The dialog, on the current font. It is Qt's own, so it looks and behaves the same on every system."""
        dialog = QFontDialog(self)
        dialog.setOption(QFontDialog.FontDialogOption.DontUseNativeDialog)
        dialog.setWindowTitle("Choose a Font")
        sample = dialog.findChild(QLineEdit)

        def show_sample(font):
            # The window's style sheet sets a font on every field, which would win over the dialog's own
            if sample is not None:
                sample.setStyleSheet(f"font-family: {css_family(plain_family(font.family()))};")

        dialog.currentFontChanged.connect(show_sample)
        font = QFont(self.family, self.size_now())
        apply_style(font, self.current_style() or "")
        dialog.setCurrentFont(font)
        show_sample(QFont(self.family))
        return dialog

    def choose(self):
        dialog = self.dialog()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            chosen = dialog.selectedFont()
            self.setCurrentText(plain_family(chosen.family()))
            low, high = FONT_SIZE_RANGE
            if chosen.pointSize() > 0:
                self.sizeChosen.emit(max(low, min(high, chosen.pointSize())))
            self.styleChosen.emit(style_of(chosen))
        dialog.deleteLater()
