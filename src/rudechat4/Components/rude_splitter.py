#!/usr/bin/env python3
"""A two-pane splitter that keeps the sizes the user chose when the window is resized."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QSplitter


class RudeSplitter(QSplitter):
    """Set ``pixels`` to hold pane number ``held`` at that size, or else ``share`` to give the first that part of the
        room.

        Without this Qt stretches both panes with the window, and a narrow window would lose the chosen size for good.
    """
    dragged = pyqtSignal()  # The user moved the divider. ``pixels`` or ``share`` now says where to.

    def __init__(self, orientation, pixels=None, share=0.5):
        super().__init__(orientation)
        self.pixels = pixels
        self.share = share
        self.held = 1
        self.setChildrenCollapsible(False)  # A pane dragged to nothing would be hard to find again
        self.setHandleWidth(5)
        self.splitterMoved.connect(self._moved)

    def apply(self):
        total = sum(self.sizes())
        if total <= 0 or self.count() < 2 or self.widget(0).isHidden() or self.widget(1).isHidden():
            return  # Not laid out yet, or there is nothing to divide
        # Not the sum above: a pane that has just been shown again has no divider counted for it yet
        length = self.width() if self.orientation() == Qt.Orientation.Horizontal else self.height()
        total = length - self.handleWidth()
        if self.pixels is None:
            first = round(total * self.share)
        else:
            first = self.pixels if self.held == 0 else total - self.pixels
        self.setSizes([max(first, 0), max(total - first, 0)])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.apply()

    def _moved(self, _position, _index):
        first, second = self.sizes()
        if self.pixels is not None:
            self.pixels = self.sizes()[self.held]
        elif first + second:
            self.share = first / (first + second)
        self.dragged.emit()
