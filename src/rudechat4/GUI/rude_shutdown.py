#!/usr/bin/env python3
import random

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

class RudeShutdown(QWidget):
    def __init__(self, master):
        super().__init__()
        self.master = master

        self.init_layout()

    def center(self):
        screen = QGuiApplication.primaryScreen().geometry()

        width = (screen.width() / 2) - 100
        height = (screen.height() / 2) - 75

        self.master.move(int(width), int(height))

    def init_layout(self):
        shutdown_messages = ["Closing RudeChat...", "Shutting Down...", "Goodbye <3...", "Exiting RudeChat...", "Hang on to your butts...", "racko says hi!", "Sleep well...!", "We put men kissing in your config folder", "rudechat420: now with more weed", "Please hire racko :("]
        chosen_message = random.choice(shutdown_messages)
        layout = QVBoxLayout()

        self.label = QLabel(chosen_message)
        layout.addWidget(self.label)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setLayout(layout)

        self.master.resize(200, 100)
        self.center()

        # Ensure the shutdown window is focused and on top
        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.CustomizeWindowHint)
        self.setFocus()
        self.raise_()
        self.activateWindow()
