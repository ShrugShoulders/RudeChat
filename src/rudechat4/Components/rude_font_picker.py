#!/usr/bin/env python3
"""A drop-down of the fonts on this computer, for the font settings."""
from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QComboBox, QStyledItemDelegate

from rudechat4.Util.fonts import usable_family


class FontNameDelegate(QStyledItemDelegate):
    """Draws each name in its own font, loading only the fonts of the rows on screen.

    A font set on the items themselves is loaded for every item as soon as the box is put in a window, which
    held the whole client up for seconds on computers with many fonts. So the font is chosen at paint time,
    and the size of a row is worked out in the usual font.
    """

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        name = index.data(Qt.ItemDataRole.DisplayRole)
        # A symbol or other-script font with no Latin letters keeps the usual one, so its name can be read.
        # So does a bitmap font, such as macOS's "GB18030 Bitmap", which Qt warns it can't measure.
        if name and "bitmap" not in name.casefold() \
                and QFontDatabase.WritingSystem.Latin in QFontDatabase.writingSystems(name):
            option.font.setFamilies([name])

    def paint(self, painter, option, index):
        if self.is_separator(index):
            painter.save()
            painter.setPen(option.palette.mid().color())
            middle = option.rect.center().y()
            painter.drawLine(option.rect.left(), middle, option.rect.right(), middle)
            painter.restore()
            return
        super().paint(painter, option, index)

    def sizeHint(self, option, index):
        if self.is_separator(index):
            return QSize(0, 7)
        metrics = option.fontMetrics
        width = metrics.horizontalAdvance(index.data(Qt.ItemDataRole.DisplayRole) or "")
        return QSize(width * 5 // 4 + 16, metrics.height() + 6)  # Room for a wider font than the usual one

    @staticmethod
    def is_separator(index):
        return index.data(Qt.ItemDataRole.AccessibleDescriptionRole) == "separator"


class RudeFontPicker(QComboBox):
    """Every installed font: the monospace ones, which keep chat art and columns lined up, then the rest."""

    def __init__(self, parent, choices, current):
        """``choices`` is ``(monospace, others)`` from ``font_choices``. A saved font that isn't usable here shows
        as the font drawn in its place."""
        super().__init__(parent)
        monospace, others = choices
        self.addItems(monospace)
        if others:
            self.insertSeparator(self.count())
            self.addItems(others)
        shown = usable_family(current)
        if shown not in (*monospace, *others):
            self.insertItem(0, shown)
        self.setCurrentText(shown)
        self.setItemDelegate(FontNameDelegate(self))
        self.setMaxVisibleItems(20)
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")  # A scrolling list, not one as tall as the screen
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):
        """Scrolling the settings page past this field must not change the font."""
        event.ignore()
