#!/usr/bin/env python3
"""The settings window: every setting on its own tab, each with its own Save and Revert buttons.

A tab holds its changes until it is saved, and saving writes only what was changed there. Leaving a tab with
unsaved changes (another tab, another server, closing the window, quitting) asks what to do with them first.
"""
import configparser
import logging

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QComboBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from rudechat4.Components.rude_color_option import RudeColorOption
from rudechat4.GUI.rude_colours import RudeColours
from rudechat4.GUI.rude_config_gui import RudeConfigGui
from rudechat4.GUI.rude_config_server import RudeConfigServer
from rudechat4.Util import config_store, shortcuts, themes
from rudechat4.Util.atomic_write import make_private_dir
from rudechat4.global_variables import ICON_FILE

APPEARANCE_ENDINGS = ("_bg", "_fg", "_color", "_font_family", "_font_size")


def is_appearance(section, option):
    if section == "Layout":  # The pane sizes are set by dragging the dividers, so no tab shows them
        return option in ("side_pane", "top_list", "show_topic", "show_nick_label", "show_menu_bar")
    return section not in (shortcuts.SECTION, "DCC") and option.endswith(APPEARANCE_ENDINGS)


# tab -> which of the app settings it shows. Every setting belongs to exactly one.
APP_TABS = {
    "appearance": is_appearance,
    "chat": lambda section, option: (section not in (shortcuts.SECTION, "DCC", "Layout")
                                     and not is_appearance(section, option)),
    "shortcuts": lambda section, option: section == shortcuts.SECTION,
    "dcc": lambda section, option: section == "DCC",
}

TITLES = {"servers": "Servers", "appearance": "Appearance", "chat": "Chat && Entry", "shortcuts": "Shortcuts",
          "dcc": "DCC", "colours": "Nickname Colours"}


class AppSettingsForm(RudeConfigGui):
    """The part of the app settings that one tab shows."""

    def __init__(self, parent, config_file, close_callback, tab):
        self.belongs = APP_TABS[tab]  # Needed while the parent class builds the fields
        super().__init__(parent, config_file, close_callback)

    def field_groups(self):
        groups = []
        for title, section, options in super().field_groups():
            shown = [option for option in options if self.belongs(section, option)]
            if shown:
                groups.append((title, section, shown))
        return groups


class SettingsPage(QWidget):
    """One tab. Subclasses say whether there are unsaved changes, and save or drop them."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.layout_ = QVBoxLayout(self)

    def add_buttons(self):
        row = QHBoxLayout()
        row.addStretch(1)
        self.revert_button = QPushButton("Revert")
        self.revert_button.clicked.connect(lambda _=False: self.revert())
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(lambda _=False: self.save())
        row.addWidget(self.revert_button)
        row.addWidget(self.save_button)
        self.layout_.addLayout(row)
        self.changed()

    def changed(self):
        """Enable the buttons and mark the tab while something differs from what is saved."""
        if not hasattr(self, "save_button"):
            return  # Still being built
        dirty = self.is_dirty()
        self.save_button.setEnabled(dirty)
        self.revert_button.setEnabled(dirty)
        self.window_.mark(self, dirty)

    def refresh(self):
        """Show what is saved now, unless there are changes to keep."""
        if not self.is_dirty():
            self.revert()

    def is_dirty(self):
        raise NotImplementedError

    def save(self, apply=True):
        """Write the changes. ``apply`` also puts them into effect. False means nothing was saved."""
        raise NotImplementedError

    def revert(self):
        raise NotImplementedError


class AppPage(SettingsPage):
    def __init__(self, window, tab):
        super().__init__(window)
        self.apply = True
        self.form = AppSettingsForm(self, config_store.APP, self.saved, tab)
        self.form.on_changed = self.changed
        self.layout_.addWidget(self.form)
        self.add_buttons()

    def is_dirty(self):
        return self.form.is_dirty()

    def save(self, apply=True):
        self.apply = apply
        ok = self.form.save_config()
        if ok:
            self.revert()
        return ok

    def saved(self):
        if self.apply:
            QTimer.singleShot(100, self.window_.gui.apply_app_settings)

    def revert(self):
        self.form.load_file(self.form.config_file)


class AppearancePage(AppPage):
    """The colour and font settings, with a drop-down that fills in all the colours of a theme."""

    def __init__(self, window):
        super().__init__(window, "appearance")
        row = QHBoxLayout()
        row.addWidget(QLabel("Theme"))
        self.theme_box = QComboBox()
        self.theme_box.textActivated.connect(self.use_theme)
        row.addWidget(self.theme_box, 1)
        self.layout_.insertLayout(0, row)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for attribute, text, action in (("save_theme_button", "Save as Theme...", self.save_theme),
                                        ("delete_theme_button", "Delete Theme", self.delete_theme),
                                        ("folder_button", "Open Themes Folder", self.open_themes_folder)):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, action=action: action())
            setattr(self, attribute, button)
            buttons.addWidget(button)
        self.layout_.insertLayout(1, buttons)
        self.list_themes()

    def use_theme(self, name):
        """Fill the colour fields. Nothing changes until Save, and Revert puts the old colours back."""
        theme = {**themes.THEMES, **themes.user_themes()}.get(name, {})
        for key, colour in theme.items():
            if key in self.form.entries:
                self.form.entries[key].setText(colour)
        self.theme_box.setCurrentText(name)  # So it wins over another theme with the same colours. The fields,
        self.show_theme()                    # half filled, matched neither on the way.

    def list_themes(self):
        """Fill the drop-down again, as theme files may have been added or removed."""
        chosen = self.theme_box.currentText()
        self.theme_box.clear()
        self.theme_box.addItems(themes.THEMES)
        own = list(themes.user_themes())
        if own:
            self.theme_box.insertSeparator(self.theme_box.count())
            self.theme_box.addItems(own)
        self.theme_box.addItem(themes.CUSTOM)
        self.theme_box.model().item(self.theme_box.count() - 1).setEnabled(False)  # Shown, not chosen
        self.theme_box.setCurrentText(chosen)
        self.show_theme()

    def colour_fields(self):
        return {key: entry.text() for key, entry in self.form.entries.items() if isinstance(entry, RudeColorOption)}

    def show_theme(self):
        name = themes.matching_theme(self.colour_fields(), preferred=self.theme_box.currentText())
        self.theme_box.setCurrentText(name)
        self.delete_theme_button.setEnabled(name != themes.CUSTOM and name not in themes.THEMES)

    def save_theme(self):
        """Keep the colours in the fields as a theme. This writes the theme file only, not the settings."""
        name, ok = QInputDialog.getText(self, "Save as Theme", "Name for this theme:")
        name = name.strip()
        if not ok or not name:
            return
        fields = self.colour_fields()
        theme = {key: fields[key] for key in next(iter(themes.THEMES.values())) if key in fields}
        existing = themes.saved_name(name)
        if existing:
            buttons = QMessageBox.StandardButton
            answer = QMessageBox.question(self, "Replace Theme", f"Replace the theme '{existing}'?",
                                          buttons.Yes | buttons.No, buttons.No)
            if answer != buttons.Yes:
                return
            name = existing
        try:
            themes.save_theme(name, theme)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Theme Not Saved", str(e))
            return
        self.list_themes()
        self.theme_box.setCurrentText(name)
        self.show_theme()

    def delete_theme(self):
        name = self.theme_box.currentText()
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(self, "Delete Theme",
                                      f"Delete the theme '{name}'? Your current colours stay as they are.",
                                      buttons.Yes | buttons.No, buttons.No)
        if answer != buttons.Yes:
            return
        try:
            themes.delete_theme(name)
        except OSError as e:
            QMessageBox.warning(self, "Delete Failed", f"'{name}' could not be deleted:\n{e}")
        self.list_themes()

    def open_themes_folder(self):
        try:
            make_private_dir(themes.themes_folder())
        except OSError as e:
            QMessageBox.warning(self, "Themes Folder", f"The folder could not be made:\n{e}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(themes.themes_folder()))

    def refresh(self):
        super().refresh()
        self.list_themes()

    def changed(self):
        super().changed()
        if hasattr(self, "delete_theme_button"):
            self.show_theme()


class ServerPage(SettingsPage):
    NEW_LABEL = "New server (not saved yet)"  # Its entry in the drop-down. A server name can't hold spaces.

    def __init__(self, window):
        super().__init__(window)
        self.apply = True
        names = config_store.server_names()
        self.file = names[0] if names else config_store.NEW_SERVER
        self.previous = self.file  # Where Cancel goes back to from a new server
        instructions = QLabel("Fields marked * are required. New servers connect automatically.")
        instructions.setWordWrap(True)
        self.layout_.addWidget(instructions)
        row = QHBoxLayout()
        self.selector = QComboBox()
        self.selector.currentTextChanged.connect(self.select)
        self.add_button = QPushButton("Add Server")
        self.add_button.setAutoDefault(False)
        self.add_button.clicked.connect(lambda _=False: self.add_server())
        self.delete_button = QPushButton("Delete Server")
        self.delete_button.setAutoDefault(False)
        self.delete_button.clicked.connect(lambda _=False: self.delete_server())
        row.addWidget(self.selector, 1)
        row.addWidget(self.add_button)
        row.addWidget(self.delete_button)
        self.layout_.addLayout(row)
        self.banner = QLabel("<b>New server.</b> Enter a Server Name, Server Address, Port and Nickname, "
                             "then press Save Server. Everything else is optional.")
        self.banner.setWordWrap(True)
        self.layout_.addWidget(self.banner)
        self.form = RudeConfigServer(self, self.file, self.saved)
        self.form.on_changed = self.changed
        self.form.on_renamed = self.renamed
        self.form.busy = self.busy
        self.layout_.addWidget(self.form)
        self.add_buttons()
        self.show_server(self.file)

    @property
    def adding(self):
        return self.file == config_store.NEW_SERVER

    def show_server(self, name):
        """Fill the drop-down and the form for ``name``, which may be ``NEW_SERVER``. Unsaved changes are dropped."""
        self.file = name
        self.selector.blockSignals(True)
        self.selector.clear()
        self.selector.addItems(config_store.server_names())
        if self.adding:
            self.selector.addItem(self.NEW_LABEL)
        self.selector.setCurrentText(self.NEW_LABEL if self.adding else name)
        self.selector.blockSignals(False)
        self.banner.setVisible(self.adding)
        self.add_button.setEnabled(not self.adding)
        self.delete_button.setEnabled(not self.adding)
        self.save_button.setText("Save Server" if self.adding else "Save")
        self.revert_button.setText("Cancel" if self.adding else "Revert")
        self.form.load_file(name)

    def add_server(self):
        """Show an empty server form. Changes to the server on screen are dealt with first."""
        if self.is_dirty() and not self.window_.leave(self):
            return
        self.previous = self.file
        self.show_server(config_store.NEW_SERVER)
        self.form.verticalScrollBar().setValue(0)
        self.form.entries[("IRC", "server_name")].setFocus()

    def busy(self, name):
        """True, after saying so, when the server can't be renamed or deleted right now."""
        if not self.window_.gui.server_busy(name):
            return False
        QMessageBox.warning(self, "Server Is Connecting",
                            f"'{name}' is still connecting. Try again in a moment.\n\nNothing was changed.")
        return True

    def delete_server(self):
        name = self.file
        if self.adding or self.busy(name):
            return
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "Delete Server",
            f"Delete the server '{name}'?\n\nIt is disconnected and its settings, passwords included, are removed. "
            "Its chat history, lists and logs stay in the config folder.",
            buttons.Yes | buttons.No, buttons.No)
        if answer != buttons.Yes:
            return
        try:
            config_store.delete_server(name)
        except (OSError, ValueError, configparser.Error) as e:
            logging.error(f"Could not delete {name}: {e}")
            QMessageBox.warning(self, "Delete Failed", f"'{name}' could not be deleted:\n{e}")
            return
        self.window_.gui.replace_server(name)
        names = config_store.server_names()
        self.show_server(names[0] if names else config_store.NEW_SERVER)

    def renamed(self, old, new, files):
        # Another saved server still using the old name keeps the files.
        shared = any(config_store.read_file(name).get("IRC", "server_name", fallback="").lower() == files[0].lower()
                     for name in config_store.server_names() if name != new)
        self.window_.gui.replace_server(old, new, None if shared else files, apply=self.apply)

    def select(self, name):
        """Another server was picked. Changes to the one on screen are dealt with first."""
        if name in (self.file, self.NEW_LABEL):
            return
        if self.is_dirty():
            self.selector.blockSignals(True)
            self.selector.setCurrentText(self.NEW_LABEL if self.adding else self.file)
            self.selector.blockSignals(False)
            if not self.window_.leave(self):
                return
        self.show_server(name)

    def changed(self):
        super().changed()
        if self.adding:  # Save says what is still missing, and Cancel is always a way out.
            self.save_button.setEnabled(True)
            self.revert_button.setEnabled(True)

    def refresh(self):
        if not self.adding:  # A blank new server is not thrown away by looking at another tab.
            super().refresh()

    def is_dirty(self):
        return self.form.is_dirty()

    def save(self, apply=True):
        self.apply = apply
        ok = self.form.save_config()
        if ok:
            self.revert()  # Also reads a new server's name back, so the next save doesn't see a rename again
        return ok

    def saved(self):
        if self.apply:
            QTimer.singleShot(100, self.window_.gui.apply_server_settings)

    def revert(self):
        name = self.form.config_file
        if name == config_store.NEW_SERVER:
            names = config_store.server_names()
            name = self.previous if self.previous in names else (names[0] if names else name)
        self.show_server(name)


class ColoursPage(SettingsPage):
    def __init__(self, window):
        super().__init__(window)
        self.editor = RudeColours(lambda: None, autosave=False, on_change=self.changed)
        self.layout_.addWidget(self.editor)
        self.add_buttons()

    def is_dirty(self):
        return self.editor.is_dirty()

    def save(self, apply=True):
        self.window_.gui.flush_nickname_colors()  # Colours given to new nicknames meanwhile are kept
        try:
            self.editor.commit()
        except (OSError, ValueError) as e:
            logging.error(f"Could not save the nickname colours: {e}")
            QMessageBox.warning(self, "Save Failed", f"The nickname colours could not be saved:\n{e}")
            return False
        if apply:
            self.window_.gui.reset_nick_colors()
        self.changed()
        return True

    def refresh(self):
        self.window_.gui.flush_nickname_colors()
        super().refresh()

    def revert(self):
        self.editor.reload()
        self.changed()


class SettingsWindow(QWidget):
    def __init__(self, gui):
        super().__init__()
        self.gui = gui
        self.setWindowTitle("RudeChat Settings")
        self.setWindowIcon(QIcon(ICON_FILE))
        self.pages = {}
        self.current = 0
        self.tabs = QTabWidget()
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        for name, title in TITLES.items():
            if name == "servers":
                page = ServerPage(self)
            elif name == "appearance":
                page = AppearancePage(self)
            elif name == "colours":
                page = ColoursPage(self)
            else:
                page = AppPage(self, name)
            self.pages[name] = page
            self.tabs.addTab(page, title)
        for page in self.pages.values():
            page.changed()
        self.tabs.currentChanged.connect(self.tab_changed)
        self.setMinimumSize(600, 400)
        self.resize(720, 640)

    def page(self, index):
        return list(self.pages.values())[index]

    def mark(self, page, dirty):
        index = self.tabs.indexOf(page)
        if index >= 0:
            title = list(TITLES.values())[index]
            self.tabs.setTabText(index, f"{title} •" if dirty else title)

    def show_tab(self, name):
        self.tabs.setCurrentIndex(list(self.pages).index(name))

    def _select(self, index):
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)

    def tab_changed(self, index):
        if index == self.current:
            return
        self._select(self.current)  # Stay on the tab being left while its changes are dealt with
        if self.leave(self.page(self.current)):
            self._select(index)
            self.current = index
            self.page(index).refresh()

    def ask(self, title):
        """What to do with a tab's unsaved changes: "save", "discard" or "cancel"."""
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "Unsaved Changes", f"Save your changes to {title}?",
            buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save)
        return {buttons.Save: "save", buttons.Discard: "discard"}.get(answer, "cancel")

    def leave(self, page, apply=True):
        """True when the page may be left: it had no changes, or they were saved or discarded."""
        if not page.is_dirty():
            return True
        title = self.tabs.tabText(self.tabs.indexOf(page)).replace(" •", "").replace("&&", "&")
        choice = self.ask(title)
        if choice == "save":
            return page.save(apply)
        if choice == "discard":
            page.revert()
            return True
        return False

    def settle(self):
        """Before quitting: deal with unsaved changes and close. False means the user wants to stay."""
        if not self.isVisible():
            return True
        self.raise_()
        self.activateWindow()
        if not self.leave(self.page(self.current), apply=False):
            return False
        self.close()
        return True

    def closeEvent(self, event):
        if self.leave(self.page(self.current)):
            event.accept()
        else:
            event.ignore()
