#!/usr/bin/env python3
"""Channel list widget with a right-click menu for leaving, closing or popping out a channel."""
from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QListView, QListWidget, QMenu

from rudechat4.Util.background import spawn

class RudeChannelListWidget(QListWidget):
    """List of joined channels, DMs and info tabs for one server.

        The parent must be the ``RudeGui`` window, which is stored as ``gui`` and
        used to reach the active IRC client.
    """
    def __init__(self, parent=None):
        """Enable the custom context menu and keep a reference to the GUI."""
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)
        self.gui = parent
        self.tabs = False  # A single row above or below the chat, in place of a column beside it
        self.horizontalScrollBar().rangeChanged.connect(lambda *_: self._fit_height())  # Room for it, when needed

    def set_tabs(self, tabs):
        """Lay the same entries out as a row of tabs, or back as a list. Highlights and menus work in both."""
        self.tabs = tabs
        self.setFlow(QListView.Flow.LeftToRight if tabs else QListView.Flow.TopToBottom)
        self.setSpacing(3 if tabs else 0)
        self.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if tabs
                                        else Qt.ScrollBarPolicy.ScrollBarAsNeeded)  # A row only scrolls sideways
        self._fit_height()

    def _fit_height(self):
        if self.tabs:
            bar = self.horizontalScrollBar()
            room = bar.sizeHint().height() if bar.maximum() > 0 else 0  # Under the row, not over it
            self.setFixedHeight(self.fontMetrics().height() + 2 * (self.spacing() + self.frameWidth()) + 6 + room)
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)  # Qt's "no limit"

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and getattr(self, 'tabs', False):
            self._fit_height()

    def wheelEvent(self, event):
        if not self.tabs:
            super().wheelEvent(event)
            return
        delta = event.angleDelta()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (delta.x() or delta.y()) // 2)
        event.accept()

    def show_context_menu(self, pos: QPoint):
        """Displays channel list context menu"""
        menu = QMenu(self)
        selected_item = self.currentItem()

        if not selected_item:
            return

        if any(selected_item.text().startswith(prefix) for prefix in self.gui.irc_client.chantypes):
            remove_action = QAction("Leave Channel", self)
            remove_action.triggered.connect(lambda _, item=selected_item.text(): self.exit_channel(item))
        elif selected_item.text().startswith("!"):
            remove_action = QAction("Close Info", self)
            remove_action.triggered.connect(lambda _, item=selected_item.text(): self.exit_dm(item))
        else:
            remove_action = QAction("Close DM", self)
            remove_action.triggered.connect(lambda _, item=selected_item.text(): self.exit_dm(item))


        # Pop Out Window
        pop_out_action = QAction("Pop Out", self)
        pop_out_action.triggered.connect(lambda _, item=selected_item.text(): self.gui.open_pop_out_window(item))

        split_action = QAction("Open Beside", self)
        split_action.triggered.connect(lambda _, item=selected_item.text(): self.gui.open_split_pane(item))

        # Add actions to menu
        menu.addAction(remove_action)
        menu.addAction(pop_out_action)
        menu.addAction(split_action)

        # Show menu at cursor position
        menu.exec(self.mapToGlobal(pos))

    def exit_channel(self, item):
        """Leaves a channel"""
        if not item:
            return
        channel_name = item
        reason = f"Bye!"
        spawn(self.gui.irc_client.leave_channel(channel_name, reason), loop=self.gui.irc_client.loop)

    def exit_dm(self, item):
        """Closes a DM from a user"""
        if not item:
            return
        self.gui.irc_client.close_dm(item)
