#!/usr/bin/env python3
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QColorDialog, QGridLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QWidget,
)

from rudechat4.GUI.window_theme import apply_window_theme, theme_from_settings

class NickEditor(QWidget):
    def __init__(self, callback, nick = "", color = ""):
        super().__init__()

        self.callback = callback

        self.nick = nick
        self.color = color

        self.setWindowTitle(f"Editing {self.nick}..." if self.nick != "" else "Adding new entry...")

        self.setFixedSize(336, 126)
        self.layout = QGridLayout(self)

        self.create_widgets()
        apply_window_theme(self, theme_from_settings())   # A window with no parent would draw in the system's colours

    def create_widgets(self):
        self.nick_label = QLabel("Nickname")
        self.nick_input = QLineEdit()
        self.nick_input.setText(self.nick)
        if (self.nick != ""): self.nick_input.setEnabled(False)

        self.layout.addWidget(self.nick_label, 0, 0)
        self.layout.addWidget(self.nick_input, 0, 1, 1, 2)

        self.color_label = QLabel("Color")
        self.color_input = QLineEdit()
        self.color_input.setText(self.color)
        self.color_pick = QPushButton("Pick Color")
        self.color_pick.clicked.connect(self.pick_colour)

        self.layout.addWidget(self.color_label, 1, 0)
        self.layout.addWidget(self.color_input, 1, 1)
        self.layout.addWidget(self.color_pick, 1, 2)

        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(self.save)

        self.layout.addWidget(self.save_button, 3, 0, 1, 3)

    def pick_colour(self):
        """Open the colour dialog and put the chosen colour in the box. Cancelling leaves the box as it was."""
        color = QColorDialog.getColor(QColor(self.color_input.text()), self)   # With a parent, so it takes this window's theme

        if color.isValid():
            self.color_input.setText(color.name())

    def save(self):
        colour = self.color_input.text().strip()
        if not QColor(colour).isValid():
            QMessageBox.warning(self, "Invalid Colour",
                                f"'{colour}' isn't a colour Qt understands. Use a name such as blue or a hex value such as #1b1e20.\n\nNothing was saved.")
            return
        self.callback(self.nick_input.text(), colour)
        self.close()