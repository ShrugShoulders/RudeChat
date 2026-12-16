#!/usr/bin/env python3
"""A popup grid of the 99 IRC colours, for the entry box."""
from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QRadioButton, QToolButton, QVBoxLayout,
)

from rudechat4.Util.format_codes import DEFAULT_COLOR
from rudechat4.Util.rude_formatter import IRC_COLORS as COLOR_HEX
from rudechat4.global_variables import IRC_COLORS as COLOR_NAMES

COLUMNS = 16          # The 16 classic colours fill the first row.
RECENT_LIMIT = 8      # Colours used lately, shown above the grid.
_NAMES = {code: name for name, code in COLOR_NAMES.items()}


def place_popup(anchor, size, available):
    """Where to put a popup of ``size`` so it is fully visible: just below ``anchor``, or just above it when the
    room below is too small. It is moved left if it would pass the right edge, and kept inside the screen when
    neither side has room. ``anchor`` and ``available`` are ``QRect``s in screen coordinates."""
    x = min(anchor.left(), available.right() - size.width() + 1)
    x = max(x, available.left())
    below = anchor.bottom() + 1
    if below + size.height() <= available.bottom() + 1:
        y = below
    elif anchor.top() - size.height() >= available.top():
        y = anchor.top() - size.height()
    else:
        y = max(available.top(), available.bottom() + 1 - size.height())
    return QPoint(x, y)


def color_label(code):
    """``Red (04)`` for a colour number. Only 0 to 15 have names that describe them (see docs/text-formatting.md), so
    the rest are just ``Colour 42``."""
    code = f"{int(code):02d}"
    if int(code) < 16 and code in _NAMES:
        return f"{_NAMES[code]} ({code})"
    return f"Colour {code}"


class RudeColorPicker(QFrame):
    """Pick a text or background colour. ``picked(number, is_background)`` is emitted and the popup closes.

    A click on 99 means the default colour. The last few picks stay at the top for next time.
    """
    picked = pyqtSignal(int, bool)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.recent = []   # (number, is_background), newest first
        self.buttons = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)

        mode = QHBoxLayout()
        self.text_mode = QRadioButton("Text")
        self.background_mode = QRadioButton("Background")
        self.text_mode.setChecked(True)
        for button in (self.text_mode, self.background_mode):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            mode.addWidget(button)
        mode.addStretch(1)
        outer.addLayout(mode)

        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(2)
        self.recent_label = QLabel("Recent")
        self.recent_row.addWidget(self.recent_label)
        self.recent_row.addStretch(1)
        outer.addLayout(self.recent_row)

        grid = QGridLayout()
        grid.setSpacing(2)
        numbers = [DEFAULT_COLOR] + list(range(0, 99))
        for position, number in enumerate(numbers):
            button = self.swatch(number)
            button.clicked.connect(lambda checked=False, n=number: self.choose(n))
            self.buttons[number] = button
            grid.addWidget(button, position // COLUMNS, position % COLUMNS)
        outer.addLayout(grid)
        self.show_recent()

    @staticmethod
    def swatch(number):
        button = QToolButton()
        button.setFixedSize(22, 22)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if number == DEFAULT_COLOR:
            button.setText("×")
            button.setToolTip("Default colour (99)")
            button.setStyleSheet("QToolButton { border: 1px solid #888; }")
        else:
            code = f"{number:02d}"
            button.setToolTip(color_label(number))
            button.setStyleSheet(f"QToolButton {{ background: {COLOR_HEX.get(code, '#808080')}; border: 1px solid #555; }}"
                                 "QToolButton:hover { border: 2px solid #ffffff; }")
        return button

    def is_background(self):
        return self.background_mode.isChecked()

    def choose(self, number, background=None):
        """Remember ``number`` and tell the entry. ``background`` defaults to the mode shown."""
        background = self.is_background() if background is None else background
        self.remember(number, background)
        self.hide()
        self.picked.emit(number, background)

    def remember(self, number, background):
        entry = (number, background)
        if entry in self.recent:
            self.recent.remove(entry)
        self.recent.insert(0, entry)
        del self.recent[RECENT_LIMIT:]
        self.show_recent()

    def show_recent(self):
        while self.recent_row.count() > 2:
            item = self.recent_row.takeAt(1)
            if item.widget():
                item.widget().deleteLater()
        self.recent_label.setVisible(bool(self.recent))
        for number, background in self.recent:
            button = self.swatch(number)
            kind = "background" if background else "text"
            button.setToolTip(f"{button.toolTip()}, {kind}")
            if background:
                button.setText("▄")
            button.clicked.connect(lambda checked=False, n=number, b=background: self.choose(n, b))
            self.recent_row.insertWidget(self.recent_row.count() - 1, button)

    def open_at(self, anchor):
        """Show the popup next to ``anchor``, a ``QRect`` in screen coordinates, kept fully on the screen."""
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        self.move(place_popup(anchor, self.size(), available) if available else anchor.bottomLeft())
        self.show()
