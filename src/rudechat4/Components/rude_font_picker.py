#!/usr/bin/env python3
"""A button that shows a font setting and changes it in Qt's font dialog."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QDialog, QFontDialog, QLineEdit, QPushButton

from rudechat4.Util.config_values import FONT_SIZE_RANGE
from rudechat4.Util.fonts import css_family, plain_family, usable_family


class RudeFontPicker(QPushButton):
    """The family, and the size when the dialog is accepted. Styles such as bold are not settings.

    The size is the field beside it: ``current_size`` says what it holds, and ``sizeChosen`` says what the
    dialog chose.

    A list of the installed fonts is made only when the dialog is opened. A drop-down had to make one each time
    the settings were shown, which was slow on computers with many fonts.
    """

    familyChanged = pyqtSignal(str)
    sizeChosen = pyqtSignal(int)

    def __init__(self, parent, current, current_size=lambda: None):
        """A saved font that isn't usable here shows as the font drawn in its place."""
        super().__init__(parent)
        self.setAutoDefault(False)  # Enter in a field must not open the dialog
        self.family = ""
        self.current_size = current_size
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
        return int(text) if text.isdigit() and low <= int(text) <= high else 12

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
        dialog.setCurrentFont(QFont(self.family, self.size_now()))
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
        dialog.deleteLater()
