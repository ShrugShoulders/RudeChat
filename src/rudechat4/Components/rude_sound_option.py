#!/usr/bin/env python3
"""Sound file input row: a text field, a Browse button and a Play button to try the sound."""
import os
import threading

from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QSizePolicy, QToolButton, QWidget

from rudechat4.Util import sound


class RudeSoundOption(QWidget):
    """Widget for editing the path of a sound file. Use ``text`` and ``setText`` to read and write it."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setLayout(QHBoxLayout())
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self.inputField = QLineEdit(self)
        self.inputField.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.inputField.setPlaceholderText('Blank uses the built-in sound')
        self.browseButton = QToolButton(self)
        self.browseButton.setText('Browse...')
        self.browseButton.clicked.connect(self.browse)
        self.playButton = QToolButton(self)
        self.playButton.setText('Play')
        self.playButton.clicked.connect(self.play)

        self.layout().addWidget(self.inputField)
        self.layout().addWidget(self.browseButton)
        self.layout().addWidget(self.playButton)

    def setText(self, text):
        self.inputField.setText(text)

    def text(self):
        return self.inputField.text()

    def browse(self):
        """Choose a file. Does nothing if the dialog is cancelled."""
        start = self.text().strip()
        folder = os.path.dirname(start) if start else os.path.expanduser('~')
        path, _ = QFileDialog.getOpenFileName(self, 'Choose a notification sound', folder, sound.file_filter())
        if path:
            self.setText(path)

    def play(self):
        """Play the chosen file, or say why it can't be played. A blank field plays nothing."""
        path = self.text().strip()
        if not path:
            return
        problem = sound.check_sound_file(path)
        if problem:
            self.inputField.setToolTip(problem)
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(self, 'Sound', problem)
            return
        threading.Thread(target=sound.play_sound_file, args=(path,), daemon=True).start()
