#!/usr/bin/env python3
import configparser
import logging

from rudechat4.Util.digits import is_digits
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIntValidator, QKeySequence
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QKeySequenceEdit, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from rudechat4.Client import rude_ircutil
from rudechat4.Components.rude_color_option import RudeColorOption
from rudechat4.Components.rude_sound_option import RudeSoundOption
from rudechat4.Util import sound
from rudechat4.Components.rude_emoji_font_picker import RudeEmojiFontPicker
from rudechat4.Components.rude_font_picker import RudeFontPicker
from rudechat4.GUI.channel_expand import ChannelExp
from rudechat4.Util import config_store
from rudechat4.Util import shortcuts
from rudechat4.Util.config_values import FONT_SIZE_RANGE
from rudechat4.Util.fonts import font_problem
from rudechat4.Util.layouts import CHOICES as LAYOUT_CHOICES
from rudechat4.Util.rude_logger import configure_logging

class RudeConfigGui(QScrollArea):
    def __init__(self, parent, config_file, close_callback):
        super().__init__(parent)
        self.config_file = config_file
        self.close_callback = close_callback
        self.setViewportMargins(-10, 0, -10, -10)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.widget = QWidget()
        self.widget.layout = QVBoxLayout(self.widget)
        self.setWidget(self.widget)

        # The window opens at this size and can be resized. Below the minimum the fields would be cut off.
        self.parent().setMinimumSize(*self.MINIMUM_SIZE)
        self.parent().resize(*self.DEFAULT_SIZE)

        self.config = config_store.read_file(config_file)
        self.add_new_options()

        self.defaults = {}      # option -> text shown when the file has no value for it
        self.dependencies = {}  # option -> checkbox option that switches it on or off
        self.exclusions = {}    # checkbox option -> checkbox options it switches off when it is ticked
        self.entries = {}
        self.labels = {}
        self.channel_values = {}  # channel-list option -> comma separated text, edited in memory until saved
        self.loaded = {}        # (section, option) -> what its field showed when the file was last read or saved
        self.on_changed = lambda: None  # Called when a field changes, for whoever shows the unsaved state

        self.start()

    DEFAULT_SIZE = (450, 500)
    MINIMUM_SIZE = (360, 300)

    # Options added after the first release, as {section: {option: default}}. A gui_config.ini
    # written by an older version lacks them, so they are added here and the window can show them.
    NEW_GUI_OPTIONS = {'Chat': {'window_font_style': '', 'chat_font_style': '', 'emoji_font_family': ''},
                       'Lists': {'list_font_style': ''},
                       'Entry': {'entry_font_style': '', 'spellcheck': 'true', 'spellcheck_language': 'en', 'format_bar': 'false',
                                'format_preview': 'true', 'format_shorthand': 'false', 'emoji_autocomplete': 'true'},
                       shortcuts.SECTION: shortcuts.default_shortcuts(),
                       'Layout': {'side_pane': 'right', 'top_list': 'users', 'show_topic': 'true',
                                  'show_nick_label': 'true', 'show_menu_bar': 'true', 'channel_list': 'side'},
                       'DCC': {'dcc_enabled': 'true', 'dcc_download_folder': '', 'dcc_max_file_mb': '0',
                               'dcc_allow_private': 'false', 'dcc_auto_resume': 'true', 'dcc_max_transfers': '0', 'dcc_offer_limits': 'false',
                               'dcc_external_ip': '', 'dcc_port_range': '', 'dcc_offer_timeout': '300'}}

    def add_new_options(self):
        """Fill gui_config.ini with the newer options it doesn't have yet. Other files are left alone."""
        if self.config_file != config_store.APP:
            return
        for section, options in self.NEW_GUI_OPTIONS.items():
            if not self.config.has_section(section):
                self.config.add_section(section)
            for option, default in options.items():
                if not self.config.has_option(section, option):
                    self.config.set(section, option, default)

    def start(self):
        self.label_map = {
            'window_bg' : ['Window BG Color', 'color'],
            'window_fg' : ['Window FG Color', 'color'],
            'window_font_family' : ['Window Font Family', 'font'],
            'window_font_size' : ['Window Font Size', 'int'],
            'window_font_style' : ['Window Font Style (bold, italic, underline, strikeout)', 'string'],
            'chat_bg' : ['Chat BG Color', 'color'],
            'chat_fg' : ['Chat FG Color', 'color'],
            'chat_font_family' : ['Chat Font Family', 'font'],
            'chat_font_size' : ['Chat Font Size', 'int'],
            'chat_font_style' : ['Chat Font Style (bold, italic, underline, strikeout)', 'string'],
            'emoji_font_family' : ['Emoji Font', 'emoji_font'],

            'entry_bg' : ['Entry BG Color', 'color'],
            'entry_fg' : ['Entry FG Color', 'color'],
            'entry_selected_bg' : ['Entry Selection Colour', 'color'],
            'entry_font_family' : ['Entry Font Family', 'font'],
            'entry_font_size' : ['Entry Font Size', 'int'],
            'entry_font_style' : ['Entry Font Style (bold, italic, underline, strikeout)', 'string'],
            'spellcheck' : ['Check Spelling', 'bool'],
            'spellcheck_language' : ['Spell Check Language (en, es, fr, de...)', 'string'],
            'emoji_autocomplete' : ['Suggest Emoji While Typing :name', 'bool'],
            'format_bar' : ['Show the Formatting Buttons', 'bool'],
            'format_preview' : ['Show Colours and Formats While Typing', 'bool'],
            'format_shorthand' : ['Turn *bold*, _italic_, __underline__ and ~~strike~~ into Formatting', 'bool'],

            'list_bg' : ['List BG Color', 'color'],
            'list_font_family' : ['List Font Family', 'font'],
            'list_font_size' : ['List Font Size', 'int'],
            'list_font_style' : ['List Font Style (bold, italic, underline, strikeout)', 'string'],
            'list_channel_current_bg' : ['Current Channel BG Color', 'color'],
            'list_channel_needwho_fg' : ['Detached Channels FG Color', 'color'],
            'list_server_fg' : ['Server FG Color', 'color'],
            'list_channel_fg' : ['Channel FG Color', 'color'],
            'list_user_fg': ['User FG Color', 'color'],
            'list_user_away_fg' : ['Away User FG Color', 'color'],

            'main_nickname_color' : ['Nickname Color', 'color'],
            'generate_nickname_colors' : ['Generate Nickname Colors', 'bool'],
            'minimize_to_tray' : ['Minimize to Tray', 'bool'],
            'highlight_all_nicknames' : ['Highlight All Nicks', 'bool'],
            'tab_complete_terminator' : ['Tab Autocomplete Terminator', 'string'],
            'turn_logging_on' : ['Turn On Logging', 'bool'],
            'scrollbar_bg' : ['Scrollbar Background', 'color'],
            'url_color' : ['URL Highlight Color', 'color'],

            'side_pane' : ['User and Channel Lists On the', 'choice'],
            'top_list' : ['List On Top', 'choice'],
            'channel_list' : ['Channel List (Tabs, or a Tree of All Servers)', 'choice'],
            'show_topic' : ['Show the Topic Bar', 'bool'],
            'show_nick_label' : ['Show the Nickname and Channel Label', 'bool'],
            'show_menu_bar' : ['Show the Menu Bar (Windows and Linux)', 'bool'],

            'dcc_enabled' : ['Allow DCC (direct file transfers and chats)', 'bool'],
            'dcc_download_folder' : ['Download Folder (blank: Downloads/RudeChat)', 'string'],
            'dcc_max_file_mb' : ['Largest File to Accept (MB, 0 = no limit)', 'string'],
            'dcc_allow_private' : ['Allow Private Network Addresses', 'bool'],
            'dcc_auto_resume' : ['Continue Partial Downloads', 'bool'],
            'dcc_max_transfers' : ['Most Transfers at Once (0 = no limit)', 'string'],
            'dcc_offer_limits' : ['Limit Offers Waiting for an Answer', 'bool'],
            'dcc_external_ip' : ['Your Public IP (blank: use the connection)', 'string'],
            'dcc_port_range' : ['Listening Ports, e.g. 50000-50100 (blank: any)', 'string'],
            'dcc_offer_timeout' : ['Seconds to Wait for an Answer', 'string']
        }
        for option, label in shortcuts.LABELS.items():
            self.label_map[option] = [label, 'shortcut']

        configure_logging()
        self.entries = {}
        self.create_widgets()

    # Option kinds and their allowed ranges. Kinds not listed here are plain text.
    NUMBER_RANGES = {'port': (1, 65535), 'minutes': (1, 1440), 'lines': (1, 50), 'milliseconds': (0, 60000), 'history': (0, 1000)}

    # Options of kind 'choice' and the values the drop-down lists. Subclasses fill it in.
    CHOICES = dict(LAYOUT_CHOICES)

    def field_groups(self):
        """Return (title, section, options) tuples in display order. Subclasses may regroup."""
        return [(section.title(), section, self.config.options(section)) for section in self.config.sections()]

    def option_value(self, section, option):
        """The file's value for an option, or the default when the file has none."""
        return self.config.get(section, option, fallback=self.defaults.get(option, ''))

    def option_info(self, option):
        """(label, kind) for an option. An option the editor doesn't know is shown as plain text."""
        return self.label_map.get(option, [option, 'string'])

    def clear_widgets(self):
        """Remove every group box and forget every field from an earlier build."""
        layout = self.widget.layout
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()
        self.entries = {}
        self.labels = {}

    def font_picker(self, parent, section, option, value):
        """The button for a ``*_font_family`` option. It also sets the ``*_font_size`` and ``*_font_style`` fields
        beside it, so the dialog changes every font value."""
        size_option = option.replace('_family', '_size')
        style_option = option.replace('_family', '_style')

        def size_field():
            return self.entries.get((section, size_option))

        def style_field():
            return self.entries.get((section, style_option))

        picker = RudeFontPicker(parent, value, lambda: size_field().text() if size_field() else None,
                                lambda: style_field().text() if style_field() else None)
        picker.sizeChosen.connect(lambda size: size_field().setText(str(size)) if size_field() else None)
        picker.styleChosen.connect(lambda style: style_field().setText(style) if style_field() else None)
        return picker

    def prepare_config(self):
        """Hook for subclasses to adjust ``self.config`` after a file is read."""

    def rebuild(self):
        self.create_widgets()

    def load_file(self, config_file):
        """Show another file. A fresh parser is used so nothing from the previous file carries over."""
        self.config = config_store.read_file(config_file)
        self.config_file = config_file
        self.add_new_options()
        self.prepare_config()
        self.rebuild()

    def create_widgets(self):
        self.clear_widgets()
        for title, section, options in self.field_groups():
            row_count = 0  # Track row number for grid positioning
            section_frame = QGroupBox(title)

            section_frame.layout = QGridLayout(section_frame)
            section_frame.layout.setColumnStretch(0, 1)
            section_frame.layout.setColumnStretch(1, 1)

            for option in options:
                label_text, kind = self.option_info(option)
                label = QLabel(section_frame, text=label_text)
                label.setWordWrap(True)  # A long label takes a second line instead of being cut off
                label.setSizePolicy(QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred))

                label.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignTrailing|Qt.AlignmentFlag.AlignVCenter)

                section_frame.layout.addWidget(label, row_count, 0, 1, 1)

                value = self.option_value(section, option)

                match kind:
                    case 'bool':
                        entry = QCheckBox(section_frame)
                        entry.setChecked(configparser.RawConfigParser.BOOLEAN_STATES.get(value.strip().lower(), False))

                    case 'int':
                        entry = QLineEdit(section_frame)
                        entry.setInputMask("99")
                        entry.setText(value)

                    case 'port' | 'minutes' | 'lines' | 'milliseconds' | 'history':
                        low, high = self.NUMBER_RANGES[kind]
                        entry = QLineEdit(section_frame)
                        entry.setValidator(QIntValidator(low, high, entry))
                        entry.setText(value)

                    case 'password':
                        entry = QLineEdit(section_frame)
                        entry.setEchoMode(QLineEdit.EchoMode.Password)
                        entry.setText(value)

                    case 'color':
                        entry = RudeColorOption(section_frame)
                        entry.setText(value)

                    case 'sound':
                        entry = RudeSoundOption(section_frame)
                        entry.setText(value)

                    case 'choice':
                        entry = QComboBox(section_frame)
                        choices = list(self.CHOICES.get(option, ()))
                        if value not in choices:
                            choices.append(value)  # Keep a value this editor doesn't list, so saving never drops it.
                        entry.addItems(choices)
                        entry.setCurrentText(value)

                    case 'font':
                        entry = self.font_picker(section_frame, section, option, value)

                    case 'emoji_font':
                        entry = RudeEmojiFontPicker(section_frame, value)

                    case 'shortcut':
                        entry = QKeySequenceEdit(section_frame)
                        if hasattr(entry, 'setMaximumSequenceLength'):
                            entry.setMaximumSequenceLength(1)  # One key combination, not a chord of several.
                        entry.setKeySequence(QKeySequence(value, QKeySequence.SequenceFormat.PortableText))
                        entry.setClearButtonEnabled(True)

                    case 'channels':
                        entry = QPushButton(section_frame, text='Edit Channels...')
                        entry.clicked.connect(lambda _=False, o=option: self.expand_channels_list(o))

                    case _:
                        entry = QLineEdit(section_frame)
                        entry.setText(value)

                section_frame.layout.addWidget(entry, row_count, 1, 1, 2)

                self.entries[(section, option)] = entry
                self.labels[(section, option)] = label
                row_count += 1

            if section == shortcuts.SECTION:
                reset = QPushButton(section_frame, text='Reset Shortcuts to Defaults')
                reset.clicked.connect(self.reset_shortcuts)
                section_frame.layout.addWidget(reset, row_count, 0, 1, 3)

            self.widget.layout.addWidget(section_frame)

        self.apply_dependencies()
        self.apply_exclusions()
        self.loaded = self.raw_values()
        for entry in self.entries.values():
            self.watch(entry)
        self.on_changed()

    def watch(self, entry):
        """Report edits to ``entry``."""
        if isinstance(entry, QCheckBox):
            signal = entry.toggled
        elif isinstance(entry, QComboBox):
            signal = entry.currentTextChanged
        elif isinstance(entry, RudeFontPicker):
            signal = entry.familyChanged
        elif isinstance(entry, QKeySequenceEdit):
            signal = entry.keySequenceChanged
        elif isinstance(entry, (RudeColorOption, RudeSoundOption)):
            signal = entry.inputField.textChanged
        elif isinstance(entry, QLineEdit):
            signal = entry.textChanged
        else:
            return  # A button. Its channel list reports through set_channels.
        signal.connect(lambda *_: self.on_changed())

    def raw_values(self):
        """What every field shows now, as text, without checking it."""
        values = {}
        for (section, option), entry in self.entries.items():
            if isinstance(entry, QCheckBox):
                value = str(entry.isChecked())
            elif isinstance(entry, (QComboBox, RudeFontPicker)):  # Before QPushButton, which a font picker is
                value = entry.currentText()
            elif isinstance(entry, QKeySequenceEdit):
                value = entry.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            elif isinstance(entry, QPushButton):
                value = self.channel_values.get(option, '')
            else:
                value = entry.text()
            values[(section, option)] = value
        return values

    def is_dirty(self):
        return self.raw_values() != self.loaded

    def reset_shortcuts(self):
        """Put every shortcut field back to its default. Nothing is saved until Apply."""
        for (section, option), entry in self.entries.items():
            if section == shortcuts.SECTION and isinstance(entry, QKeySequenceEdit):
                entry.setKeySequence(QKeySequence(shortcuts.DEFAULTS.get(option, ''),
                                                  QKeySequence.SequenceFormat.PortableText))

    def apply_exclusions(self):
        """Untick the listed checkboxes when their controlling checkbox is ticked by the user."""
        for (section, option), controller in self.entries.items():
            if not isinstance(controller, QCheckBox) or option not in self.exclusions:
                continue
            others = [self.entries.get((section, name)) for name in self.exclusions[option]]

            def on_toggled(checked, others=others):
                if checked:
                    for other in others:
                        if isinstance(other, QCheckBox):
                            other.setChecked(False)

            controller.toggled.connect(on_toggled)

    def apply_dependencies(self):
        """Grey out an option while the checkbox it depends on is off."""
        for (section, option), entry in self.entries.items():
            controller = self.entries.get((section, self.dependencies.get(option)))
            if not isinstance(controller, QCheckBox):
                continue
            label = self.labels[(section, option)]

            def set_enabled(enabled, entry=entry, label=label):
                entry.setEnabled(enabled)
                label.setEnabled(enabled)

            controller.toggled.connect(set_enabled)
            set_enabled(controller.isChecked())

    def expand_channels_list(self, option='auto_join_channels'):
        """Open the list editor for one comma separated channel option."""
        current = self.channel_values.get(option)
        if current is not None:
            self.expander = ChannelExp(current, lambda value, o=option: self.set_channels(value, o))

            self.expander.show()

    def set_channels(self, new_channels, option='auto_join_channels'):
        if self.config.has_section('IRC'):
            self.config.set('IRC', option, new_channels)
            self.channel_values[option] = new_channels
            self.on_changed()
        else:
            logging.error("IRC section missing in config for channel save.")

    def check_required(self):
        """False, after telling the user, when a field that must be filled in is empty."""
        return True

    def rename_choice(self, old, new):
        """What a changed server name means: "rename", "copy" or "cancel". Only the server form asks."""
        return "copy"

    def busy(self, name):
        """True when a server can't be renamed right now. The settings window says when."""
        return False

    def server_using_name(self, name):
        """Another saved server that is called ``name``, by its entry or its ``server_name``, or None.

        Capitals don't count. The server being edited is left out, so it can be renamed to its own entry name.
        """
        wanted = name.lower()
        for key in config_store.server_names():
            if key == self.config_file:
                continue
            server_name = config_store.read_file(key).get('IRC', 'server_name', fallback='').strip()
            if wanted in (key.lower(), server_name.lower()):
                return key
        return None

    def warn_name_in_use(self, name, holder):
        where = "" if holder.lower() == name.lower() else f", saved as '{holder}'"
        QMessageBox.warning(self, "Server Name In Use",
                            f"There is already a server named '{name}'{where}.\n\nNothing was saved.")

    def save_config(self):
        """Check the fields and write the ones that changed. Returns False when nothing was saved."""
        try:
            if not self.check_required():
                return False

            # Create a new configuration object
            new_config = config_store.new_settings()

            for (section, option), entry in self.entries.items():
                label_text, kind = self.option_info(option)
                match kind:
                    case 'bool':
                        value = str(entry.isChecked())
                    case 'channels':
                        value = self.channel_values.get(option, '')
                    case 'choice':
                        value = entry.currentText()
                    case 'emoji_font':
                        value = entry.family()
                    case 'font':
                        value = entry.currentText()
                        problem = font_problem(value)
                        if problem:
                            QMessageBox.warning(self, "Invalid Font",
                                                f"'{label_text}': {problem}\n\nNothing was saved.")
                            return False
                    case 'color':
                        value = entry.text().strip()
                        if not QColor(value).isValid():
                            QMessageBox.warning(self, "Invalid Colour",
                                                f"'{label_text}' isn't a colour Qt understands. Use a name such as blue or a hex value such as #1b1e20.\n\nNothing was saved.")
                            return False
                    case 'int':
                        value = entry.text().strip()
                        low, high = FONT_SIZE_RANGE
                        if not (is_digits(value) and low <= int(value) <= high):
                            QMessageBox.warning(self, "Invalid Value",
                                                f"'{label_text}' must be a whole number from {low} to {high}.\n\nNothing was saved.")
                            return False
                    case 'sound':
                        value = entry.text().strip()
                        problem = sound.check_sound_file(value) if value else None
                        if problem:
                            QMessageBox.warning(self, "Invalid Sound",
                                                f"'{label_text}': {problem}\n\nNothing was saved.")
                            return False
                    case 'shortcut':
                        value = entry.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                    case 'port' | 'minutes' | 'lines' | 'milliseconds' | 'history':
                        low, high = self.NUMBER_RANGES[kind]
                        if not entry.hasAcceptableInput():
                            QMessageBox.warning(self, "Invalid Value",
                                                f"'{label_text}' must be a whole number from {low} to {high}.\n\nNothing was saved.")
                            return False
                        value = entry.text()
                    case _:
                        value = entry.text()

                # Add the entry to the new configuration
                if not new_config.has_section(section):
                    new_config.add_section(section)
                new_config.set(section, option, value)

            if new_config.has_section(shortcuts.SECTION):
                problems = shortcuts.problems_in(dict(new_config.items(shortcuts.SECTION)))
                if problems:
                    QMessageBox.warning(self, "Shortcuts",
                                        "\n".join(problems) + "\n\nNothing was saved.")
                    return False

                
            # Unchanged server name, or only its capitals changed: update the server that was opened.
            # Any other new name: create a new server and leave the opened one alone.
            target_file = self.config_file
            renaming = None  # (old files name, new files name) when the server itself is renamed
            if new_config.has_option('IRC', 'server_name'):
                original_name = self.option_value('IRC', 'server_name').strip()
                new_server_name = new_config.get('IRC', 'server_name').strip()

                if new_server_name.lower() != original_name.lower():
                    new_server_name = new_server_name.lower()

                    # The name is used in file names (history, friends), so it must not be empty or contain path or shell-special characters.
                    problem = rude_ircutil.server_name_problem(new_server_name)
                    if problem:
                        QMessageBox.warning(self, "Invalid Server Name", f"{problem}\n\nNothing was saved.")
                        return False

                    target_file = new_server_name

                    # Don't overwrite a different server's settings, or take the name another one connects under.
                    holder = self.server_using_name(new_server_name)
                    if holder:
                        self.warn_name_in_use(new_server_name, holder)
                        return False

                    if config_store.exists(self.config_file):
                        choice = self.rename_choice(self.config_file, new_server_name)
                        if choice == "cancel":
                            return False
                        # A copy can't take the entry of the server it is copied from.
                        if choice == "copy" and config_store.find_server(new_server_name):
                            self.warn_name_in_use(new_server_name, self.config_file)
                            return False
                        if choice == "rename":
                            if self.busy(self.config_file):
                                return False
                            renaming = (original_name or self.config_file, new_config.get('IRC', 'server_name').strip())

            # Only what changed here is written over the saved settings, so a save never undoes a change made to it
            # elsewhere since it was read. A new file gets every field.
            write_all = not renaming and (target_file != self.config_file or not config_store.exists(self.config_file))
            output = config_store.read_file(self.config_file)
            shown = self.raw_values()
            for (section, option) in self.entries:
                if write_all or shown[(section, option)] != self.loaded.get((section, option)):
                    if not output.has_section(section):
                        output.add_section(section)
                    output.set(section, option, new_config.get(section, option))

            old_name = self.config_file
            if renaming:
                config_store.rename_server(old_name, target_file, output)
            else:
                config_store.write_file(target_file, output)

            self.config_file = target_file
            self.loaded = shown
            self.on_changed()
            if renaming:
                self.on_renamed(old_name, target_file, renaming)
            else:
                self.close_callback()
            return True
                
        except configparser.NoOptionError as e:
            logging.error(f"Error saving configuration: Option '{e.option}' not found in section '{e.section}'.")
            QMessageBox.warning(self, "Save Failed", f"Option '{e.option}' was not found in section '{e.section}'.")
        except Exception as e:
            logging.error(f"Error saving configuration: {e}")
            QMessageBox.warning(self, "Save Failed", f"The configuration could not be saved:\n{e}")
        return False
