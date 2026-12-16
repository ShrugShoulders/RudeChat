#!/usr/bin/env python3
"""A small list of emoji names under the entry box while you type ``:smi``."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

from rudechat4.Components.rude_color_picker import place_popup


class RudeEmojiSuggest(QListWidget):
    """Shows ``(name, emoji)`` pairs without taking the keyboard focus, so typing carries on in the entry.

    The entry drives it: ``show_matches`` to fill and place it, ``move`` for the arrow keys and ``current_emoji`` to
    read the choice. ``navigated`` is True once the arrow keys or the mouse have picked an item.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.navigated = False
        self.chosen = None   # Set by a click, read by the entry

    def show_matches(self, matches, anchor):
        """Fill the list and show it beside ``anchor`` (a ``QRect`` in screen coordinates)."""
        self.clear()
        for name, char in matches:
            item = QListWidgetItem(f"{char}  :{name}:")
            item.setData(Qt.ItemDataRole.UserRole, char)
            self.addItem(item)
        self.setCurrentRow(0)
        self.navigated = False
        row = self.sizeHintForRow(0) if self.count() else 20
        self.setFixedSize(max(240, self.sizeHintForColumn(0) + 12), row * self.count() + 6)
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        self.move(place_popup(anchor, self.size(), screen.availableGeometry()) if screen else anchor.bottomLeft())
        self.show()

    def step(self, delta):
        """Move the highlight by ``delta`` rows, wrapping round."""
        if self.count():
            self.setCurrentRow((self.currentRow() + delta) % self.count())
            self.navigated = True

    def current_emoji(self):
        item = self.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item is not None:
            self.setCurrentItem(item)
            self.navigated = True
            self.chosen = item.data(Qt.ItemDataRole.UserRole)
            self.itemClicked.emit(item)
        event.accept()
