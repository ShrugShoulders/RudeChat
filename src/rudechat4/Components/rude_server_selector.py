#!/usr/bin/env python3
"""Server drop-down that also reports a click on the entry that is already selected."""
from rudechat4.shared_imports import *
from rudechat4.global_variables import *


class RudeServerSelector(QComboBox):
    """A ``QComboBox`` that emits ``reselected`` when the user picks the current entry again.

    ``currentIndexChanged`` stays silent when the index doesn't change, so with one server, or
    when the user clicks the server they are already on, nothing would reload. ``activated``
    fires for those clicks, but it also fires after every real change. This class remembers
    whether the index changed since the popup opened and emits ``reselected`` only when it didn't.
    """
    reselected = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._index_changed = False
        self.currentIndexChanged.connect(self._note_change)
        self.activated.connect(self._handle_activated)

    def showPopup(self):
        self._index_changed = False
        super().showPopup()

    def _note_change(self, _index):
        self._index_changed = True

    def _handle_activated(self, index):
        changed, self._index_changed = self._index_changed, False
        if not changed and index == self.currentIndex():
            self.reselected.emit(index)
