#!/usr/bin/env python3
import logging

from PyQt6.QtWidgets import (
    QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from rudechat4.GUI.nick_editor import NickEditor
from rudechat4.Util import config_store

class RudeColours(QWidget):
    autosave = True

    def __init__(self, reset_colors, autosave=True, on_change=lambda: None):
        super().__init__()

        self.resize(350, 500)

        self.layout = QVBoxLayout(self)

        self.selectedKey = None
        self.selectedIndex = -1

        self.color_options = {}
        self.reset = reset_colors
        self.autosave = autosave  # False: changes are held until commit()
        self.on_change = on_change

        self.load_color_options()
        self.saved = dict(self.color_options)

        self.create_widgets()

    def load_color_options(self):
        """Read the saved colours. A missing, unreadable or damaged settings file gives an empty list, not a crash."""
        try:
            loaded = config_store.read_nickname_colors()
        except FileNotFoundError:
            self.color_options = {}
            return
        except (OSError, ValueError) as e:  # ValueError covers bad JSON and bytes that are not UTF-8.
            logging.error(f"Could not read the saved nickname colours: {e}. Starting with no saved colours.")
            self.color_options = {}
            return
        if not isinstance(loaded, dict):
            logging.error(f"The saved nickname colours do not hold a nickname to colour table. Starting with no saved colours.")
            self.color_options = {}
            return
        self.color_options = {str(nick): colour for nick, colour in loaded.items() if isinstance(colour, str)}
        dropped = len(loaded) - len(self.color_options)
        if dropped:
            logging.warning(f"Ignored {dropped} entries in the saved nickname colours whose colour is not text.")

    def save_color_options(self):
        if self.autosave:
            config_store.write_nickname_colors(self.color_options)
        else:
            self.on_change()

    def is_dirty(self):
        return self.color_options != self.saved

    def reload(self):
        """Drop unsaved changes and show the file as it is now."""
        self.load_color_options()
        self.saved = dict(self.color_options)
        self.selectedKey, self.selectedIndex = None, -1
        self.edit_button.setEnabled(False)
        self.filter_list(None)

    def commit(self):
        """Write the held changes over the file as it is now, which may have gained nicknames since it was read."""
        removed = [nick for nick in self.saved if nick not in self.color_options]
        changed = {nick: colour for nick, colour in self.color_options.items() if self.saved.get(nick) != colour}
        self.load_color_options()
        for nick in removed:
            self.color_options.pop(nick, None)
        self.color_options.update(changed)
        config_store.write_nickname_colors(self.color_options)
        self.saved = dict(self.color_options)
        self.filter_list(None)

    def create_widgets(self):
        # Create a search entry widget
        self.search_bar = QLineEdit(self, placeholderText="Search...")
        self.search_bar.textChanged.connect(self.filter_list)

        self.nicks_list = QTableWidget(self)
        self.nicks_list.setColumnCount(2)
        self.nicks_list.setHorizontalHeaderLabels(["Nickname", "Colour"])
        self.nicks_list.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.nicks_list.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.nicks_list.horizontalHeader().setStretchLastSection(True)
        self.nicks_list.verticalHeader().setVisible(False)

        self.layout.addWidget(self.search_bar)
        self.layout.addWidget(self.nicks_list)

        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(5)

        self.add_button = QPushButton("Add", self)
        self.add_button.clicked.connect(self.add_option)
        self.buttons.addWidget(self.add_button)

        self.edit_button = QPushButton("Edit", self)
        self.edit_button.setEnabled(False)
        self.edit_button.clicked.connect(self.edit_option)
        self.buttons.addWidget(self.edit_button)

        self.delete_button = QPushButton("Delete", self)
        self.delete_button.clicked.connect(self.delete_option)
        self.buttons.addWidget(self.delete_button)

        self.nicks_list.itemSelectionChanged.connect(self.update_index)

        self.layout.addLayout(self.buttons)

        self.update_list()

    def update_index(self):
        selected_items = self.nicks_list.selectedItems()
        if selected_items:
            key_item = self.nicks_list.item(self.nicks_list.currentRow(), 0)
            
            if key_item:
                self.selectedKey = key_item.text()
                self.selectedIndex = self.nicks_list.currentRow()
                self.edit_button.setEnabled(True)
            else:
                self.selectedKey = None
                self.selectedIndex = -1
                self.edit_button.setEnabled(False)
        else:
            self.edit_button.setEnabled(False)
            self.selectedKey = None
            self.selectedIndex = -1

    def update_list(self, filtered_options=None):
        # Clear the listbox and insert new items
        self.nicks_list.clearContents()
        
        self.nicks_list.setRowCount(len(self.color_options)) 

        # If filtered options are provided, use them; otherwise, use all options
        color_options_to_display = self.color_options if filtered_options is None else filtered_options

        self.nicks_list.setRowCount(len(color_options_to_display))

        index = 0
        for key, value in color_options_to_display.items():
            self.nicks_list.setItem(index, 0, QTableWidgetItem(key))
            self.nicks_list.setItem(index, 1, QTableWidgetItem(value))
            index += 1

        # After updating the list, reset the selected index and key if the previous selection is no longer valid
        if self.selectedIndex >= self.nicks_list.rowCount():
            self.selectedIndex = -1
            self.selectedKey = None
            self.edit_button.setEnabled(False)
        elif self.selectedIndex != -1 and self.selectedKey not in self.color_options:
            # This can happen if the selected item was deleted
            self.selectedIndex = -1
            self.selectedKey = None
            self.edit_button.setEnabled(False)

        elif self.nicks_list.rowCount() == 0:
            self.selectedIndex = -1
            self.selectedKey = None
            self.edit_button.setEnabled(False)

    def filter_list(self, event):
        # Get the search query
        query = self.search_bar.text().lower()

        # Filter the color options by the search query
        filtered_options = {key: value for key, value in self.color_options.items() if query in key.lower()}

        # Update the listbox with filtered results
        self.update_list(filtered_options)

    def add_option(self):
        # The editor starts empty, so what it saves is a new entry whatever row happens to be selected.
        self.editor = NickEditor(lambda key, value: self.save_changes(key, value, adding=True))

        self.editor.show()

    def edit_option(self):
        if self.selectedKey:
            initial_value = self.color_options[self.selectedKey]
            self.editor = NickEditor(self.save_changes, self.selectedKey, initial_value)
            self.editor.show()

    def delete_option(self):
        if self.selectedKey:
            del self.color_options[self.selectedKey]
            self.save_color_options()

            # Update the listbox
            self.update_list()
            self.selectedKey = None
            self.selectedIndex = -1
            self.edit_button.setEnabled(False)

    def save_changes(self, key, value, adding=False):
        """Store a colour. ``adding`` is True for the Add button.

            The editor can't rename: its nickname box is locked when it opens on an existing entry.
            So a save never removes another entry, and adding a name that is already there is refused.
        """
        new_key = key.strip()
        new_value = value.strip()

        if new_key and new_value:
            if adding and new_key in self.color_options:
                QMessageBox.warning(self, "Warning",
                                    f"Nickname '{new_key}' already exists. Select it and use Edit to change its colour.")
                return

            self.selectedKey = new_key
            self.color_options[new_key] = new_value
            self.save_color_options()

            # Update the listbox
            self.update_list()
            # Re-select the edited item. update_list shows every option in dictionary order, and new_key was just added.
            self.nicks_list.setCurrentCell(list(self.color_options).index(new_key), 0)
            if self.autosave:
                self.reset()
