#!/usr/bin/env python3
"""A drop-down for the emoji font: Automatic, the emoji fonts installed here, or any other font."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QComboBox, QFontDialog

from rudechat4.Util.fonts import installed_emoji_families, plain_family

AUTOMATIC = "Automatic"
OTHER = "Other font..."


class RudeEmojiFontPicker(QComboBox):
    """``family()`` is the chosen font, or an empty text for Automatic.

    The list holds the installed emoji fonts. A saved font that is not among them is kept in the list, and
    "Other font..." opens Qt's font dialog for any other family.
    """

    def __init__(self, parent, current=""):
        super().__init__(parent)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.addItem(AUTOMATIC)
        for name in installed_emoji_families():
            self.addItem(name)
        self.addItem(OTHER)
        self.set_family(current)
        self._last = self.currentIndex()
        self.activated.connect(self.on_activated)

    def family(self):
        text = self.currentText()
        return "" if text in (AUTOMATIC, OTHER) else text

    def set_family(self, name):
        name = (name or "").strip()
        if not name:
            self.setCurrentIndex(0)
            return
        index = self.findText(name, Qt.MatchFlag.MatchFixedString)   # Ignores case
        if index < 0:   # Saved, but not in the list: keep it, so saving never drops it
            self.insertItem(self.count() - 1, name)
            index = self.count() - 2
        self.setCurrentIndex(index)

    def on_activated(self, index):
        if self.itemText(index) != OTHER:
            self._last = index
            return
        dialog = QFontDialog(self)
        dialog.setOption(QFontDialog.FontDialogOption.DontUseNativeDialog)
        dialog.setCurrentFont(QFont(self.family() or "Hack"))
        if dialog.exec():
            self.set_family(plain_family(dialog.selectedFont().family()))
            self._last = self.currentIndex()
        else:
            self.setCurrentIndex(self._last)
