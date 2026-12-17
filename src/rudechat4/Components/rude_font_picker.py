#!/usr/bin/env python3
"""A drop-down of the fonts on this computer, for the font settings."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox

from rudechat4.Util.fonts import usable_family

OTHERS_HEADING = "Not monospace, so can't be used:"


class RudeFontPicker(QComboBox):
    """Every installed font: the monospace ones to choose from, then the rest greyed out.

        Chat art and columns need a monospace font, so the others are listed only to show they were found.
    """

    def __init__(self, parent, choices, current):
        """``choices`` is ``(monospace, others)`` from ``font_choices``. A saved font that isn't usable here shows
        as the font drawn in its place."""
        super().__init__(parent)
        monospace, others = choices
        self.addItems(monospace)
        if others:
            self.insertSeparator(self.count())
            for name in (OTHERS_HEADING, *others):
                self.addItem(name)
                self.model().item(self.count() - 1).setEnabled(False)
        shown = usable_family(current)
        if shown not in monospace:
            self.insertItem(0, shown)
        self.setCurrentText(shown)
        self.setMaxVisibleItems(20)
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")  # A scrolling list, not one as tall as the screen
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):
        """Scrolling the settings page past this field must not change the font."""
        event.ignore()
