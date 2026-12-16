#!/usr/bin/env python3
import configparser
import os

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QComboBox, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from rudechat4.GUI.rude_config_server import RudeConfigServer
from rudechat4.GUI.window_theme import apply_window_theme, theme_from_file
from rudechat4.global_variables import G_CONFIG_DIR

class FirstRun:
    def __init__(self, app):
        self.first_run_detect = self.load_first_run()
        self.app = app

        self.read_config()

    def load_first_run(self):
        file_path = os.path.join(G_CONFIG_DIR, "first_run.txt")
        try:
            with open(file_path, 'r') as file:
                content = file.read().strip()
                if content == '1':
                    return 1
                else:
                    return 0
        except FileNotFoundError:
            # If the file does not exist, assume it is the first run.
            return 0
        except Exception as e:
            # Handle other exceptions if needed
            print(f"An error occurred while reading the first run file: {str(e)}")
            return 0

    def read_config(self):
        config_file = os.path.join(G_CONFIG_DIR, 'gui_config.ini')

        if os.path.exists(config_file):
            color_config = configparser.ConfigParser(interpolation=None)
            color_config.read(config_file)

            self.bg_color = color_config.get('GUI', 'window_bg', fallback='black')
            self.fg_color = color_config.get('GUI', 'window_fg', fallback='#C0FFEE')

    def update_first_run(self):
        file_path = os.path.join(G_CONFIG_DIR, "first_run.txt")
        """
        Updates the first run file to indicate that the first run setup is complete.
        """
        try:
            with open(file_path, 'w') as file:
                file.write('1')
        except Exception as e:
            print(f"An error occurred while updating the first run file: {str(e)}")

    def open_client_config_window(self):
        def after_config_window_close():
            self.update_first_run()
            self.first_run_detect = 1

        def close_window():
            self.main_window.close()

        def on_config_window_close():
            QTimer.singleShot(100, after_config_window_close)
            QTimer.singleShot(200, close_window)
            return

        self.main_window = QWidget()
        self.main_window.setWindowTitle("RudeChat: First Run Configuration")
        self.main_window.resize(450, 500)

        files = os.listdir(G_CONFIG_DIR)
        config_files = [f for f in files if f.endswith(".rudeserver")]
        config_files.sort()

        if not config_files:
            QMessageBox.warning(self.main_window, "Warning", "No configuration files found.")
            self.main_window.close()
            return

        self.main_window.layout = QVBoxLayout(self.main_window)
        self.main_window.setContentsMargins(0, 0, 0, 0)

        config_window = RudeConfigServer(self.main_window, os.path.join(G_CONFIG_DIR, config_files[0]), on_config_window_close)

        def on_config_change():
            selected_config_file = selected_config_file_var.currentText()
            config_window.load_file(os.path.join(G_CONFIG_DIR, selected_config_file))

        instruction_label = QLabel("To create a new config file change the Server Name, then change the data in the fields to match the new server, when apply is clicked the file is saved. Any newly added server(s) connects automatically. Please do not use spaces or periods in server names, you'll have a bad time.")
        instruction_label.setWordWrap(True)
        self.main_window.layout.addWidget(instruction_label)

        # Menu to choose configuration file
        selected_config_file_var = QComboBox()
        selected_config_file_var.addItems(config_files)
        selected_config_file_var.currentIndexChanged.connect(on_config_change)
        self.main_window.layout.addWidget(selected_config_file_var)

        self.main_window.layout.addWidget(config_window)

        apply_window_theme(self.main_window, theme_from_file(os.path.join(G_CONFIG_DIR, 'gui_config.ini')))
        save_button = QPushButton("Start Client")
        save_button.clicked.connect(config_window.save_config)
        self.main_window.layout.addWidget(save_button)
        self.main_window.show()
        self.app.exec()

