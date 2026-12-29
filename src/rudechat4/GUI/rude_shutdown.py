#!/usr/bin/env python3
import random

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

class RudeShutdown(QWidget):
    def __init__(self, master):
        super().__init__()
        self.master = master

        self.init_layout()

    def center(self):
        """Put this window in the middle of the screen the main window is on."""
        screen = self.master.screen() or QGuiApplication.primaryScreen()
        area = screen.geometry()
        self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)

    def init_layout(self):
        shutdown_messages = ["Closing RudeChat...", "Shutting Down...", "Goodbye <3...", "Exiting RudeChat...", "Hang on to your butts...", "racko says hi!", "Sleep well...!", "We put men kissing in your config folder", "rudechat420: now with more weed", "Please hire racko :("]
        chosen_message = random.choice(shutdown_messages)
        layout = QVBoxLayout()

        self.label = QLabel(chosen_message)
        layout.addWidget(self.label)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setLayout(layout)

        # Ensure the shutdown window is focused and on top
        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.CustomizeWindowHint)
        # A long goodbye needs more than 200 wide, and the window must have its real size before it is centred.
        self.resize(self.sizeHint().expandedTo(QSize(200, 100)))
        self.center()

        self.setFocus()
        self.raise_()
        self.activateWindow()
