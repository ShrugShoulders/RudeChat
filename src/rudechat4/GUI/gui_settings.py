"""Reading gui_config.ini and applying changes to the running window. Mixed into ``RudeGui``."""
import asyncio
import configparser
import logging
import os

from rudechat4.GUI.rude_shutdown import RudeShutdown
from rudechat4.Util.atomic_write import write_text_atomically_sync
from rudechat4.Util.background import spawn
from rudechat4.Util.config_values import checked_color, checked_font_size, set_ini_value
from rudechat4.Util.dcc import DccSettings
from rudechat4.Util.event_loop import current_loop
from rudechat4.Util.fonts import usable_family
from rudechat4.Util.rude_formatter import restyle_font
from rudechat4.Util.rude_logger import enable_debug_logging
from rudechat4.Util.shortcuts import read_shortcuts
from rudechat4.global_variables import G_CONFIG_DIR


class GuiSettingsMixin:
    """Reading gui_config.ini and applying changes to the running window."""

    def read_config(self):
        config_file = os.path.join(G_CONFIG_DIR, 'gui_config.ini')

        config = configparser.ConfigParser(interpolation=None)
        if os.path.exists(config_file):
            try:
                config.read(config_file, encoding="utf-8")
            except (configparser.Error, UnicodeDecodeError, OSError) as e:
                # A half-read file would give a mix of its values and the defaults. Use the defaults.
                logging.error(f"Could not read {config_file}: {e}. Using the default settings.")
                config = configparser.ConfigParser(interpolation=None)

        # A missing file, section or key gives the default. A colour or font size
        # Qt can't use is logged and replaced by its default.
        def color(section, option, default):
            return checked_color(config.get(section, option, fallback=default), default, option)

        def flag(section, option, default):
            try:
                return config.getboolean(section, option, fallback=default)
            except ValueError:
                logging.warning(f"Invalid yes/no value for '{option}': {config.get(section, option, fallback='')!r}. Using {default}.")
                return default

        def size(section, option, default=12):
            return checked_font_size(config.get(section, option, fallback=default), default, option)

        self.window_bg = color('Chat', 'window_bg', '#1b1e20')
        self.window_fg = color('Chat', 'window_fg', '#C0FFEE')
        self.window_font_family = usable_family(config.get('Chat', 'window_font_family', fallback='Hack'))
        self.window_font_size = size('Chat', 'window_font_size')
        self.chat_bg = color('Chat', 'chat_bg', '#1b1e20')
        self.chat_fg = color('Chat', 'chat_fg', '#C0FFEE')
        self.chat_font_family = usable_family(config.get('Chat', 'chat_font_family', fallback='Hack'))
        self.chat_font_size = size('Chat', 'chat_font_size')
        self.entry_bg = color('Entry', 'entry_bg', '#1b1e20')
        self.entry_fg = color('Entry', 'entry_fg', '#C0FFEE')
        self.entry_selected_bg = color('Entry', 'entry_selected_bg', '#C0FFEE')
        self.entry_font_family = usable_family(config.get('Entry', 'entry_font_family', fallback='Hack'))
        self.entry_font_size = size('Entry', 'entry_font_size')
        self.spellcheck_enabled = flag('Entry', 'spellcheck', True)
        self.spellcheck_language = config.get('Entry', 'spellcheck_language', fallback='en').strip().lower() or 'en'
        self.format_bar_enabled = flag('Entry', 'format_bar', False)
        self.format_preview_enabled = flag('Entry', 'format_preview', True)
        self.format_shorthand_enabled = flag('Entry', 'format_shorthand', False)
        self.emoji_autocomplete_enabled = flag('Entry', 'emoji_autocomplete', True)
        self.list_bg = color('Lists', 'list_bg', '#1b1e20')
        self.list_server_fg = color('Lists', 'list_server_fg', '#C0FFEE')
        self.list_channel_fg = color('Lists', 'list_channel_fg', '#C0FFEE')
        self.list_font_family = usable_family(config.get('Lists', 'list_font_family', fallback='Hack'))
        self.list_font_size = size('Lists', 'list_font_size')
        self.list_channel_current_bg = color('Lists', 'list_channel_current_bg', 'blue')
        self.list_channel_select_bg = color('Lists', 'list_channel_select_bg', 'blue')
        self.list_channel_needwho_fg = color('Lists', 'list_channel_needwho_fg', '#a4a4a4')
        self.list_user_fg = color('Lists', 'list_user_fg', '#C0FFEE')
        self.list_user_away_fg = color('Lists', 'list_user_away_fg', '#4c6c3b')
        self.main_nickname_color = color('Utility', 'main_nickname_color', '#39ff14')
        self.generate_nickname_colors = flag('Utility', 'generate_nickname_colors', True)
        self.minimize_to_tray = flag('Utility', 'minimize_to_tray', True)
        self.log_on = flag('Utility', 'turn_logging_on', False)
        if self.log_on:
            enable_debug_logging()
        self.tab_complete_terminator = config.get('Utility', 'tab_complete_terminator', fallback=':')
        self.scrollbar_bg = color('Utility', 'scrollbar_bg', '#2a2e32')
        self.url_color = color('Utility', 'url_color', '#3d85c6')
        self.shortcut_keys = read_shortcuts(config)
        self.dcc_settings = DccSettings.from_config(config)

    def spellcheck_nicknames(self):
        """Return the nicknames in the user list, without mode prefixes, so spell check skips them."""
        try:
            prefixes = ''.join(self.irc_client.mode_values)
        except AttributeError:
            prefixes = '~&@%+!.'
        return [self.user_selector_list.item(i).text().lstrip(prefixes)
                for i in range(self.user_selector_list.count())]

    def set_misc_variables(self):
        self.nickname_colors = self.load_nickname_colors()
        self.clients = {}
        self.shutting_down = False  # True once a quit has started, so it runs only once
        self.startup_connects = set()  # background connect tasks started at launch
        self.save_locks = {}  # server name -> asyncio.Lock that guards its channel_messages file
        self.skipped_configs = {}  # config path -> file mtime, for files that failed to load or were skipped as duplicates
        self.channel_topics = {}
        self.entry_history = []
        self.popped_out_channels = {}
        self.pop_out_windows = {}
        self.server_colors = {}
        self.download_channel_list = {} 
        self.history_index = 0
        self.previous_server_index = None
        self.iconed = False
        self.rude_shutdown = RudeShutdown(self)

    def save_lock(self, server_name):
        """Return the lock that serialises saves of one server's history file."""
        return self.save_locks.setdefault(server_name, asyncio.Lock())

    def apply_settings(self):
        self.highlight_away_users()
        self.set_gui_theme()
        self.apply_font_change()
        self.apply_format_settings()
        self.load_nickname_colors()
        self.reset_nick_colors()
        self.apply_spellcheck_settings()
        self.set_shortcuts()
        self.apply_format_shortcuts()

    def apply_font_change(self):
        """Make a new font take effect now. The style sheets restyle the widgets, but the text already in the
        chat view and in the pop-outs was drawn with the old font, so it is restyled here."""
        try:
            restyle_font(self.chat_box, self.chat_font_family, self.chat_font_size)
        except Exception as e:
            logging.error(f"Error applying the font change to the chat view: {e}")
        for window, ui in list(self.pop_out_windows.values()):
            try:
                ui.apply_font_change()
            except Exception as e:  # A window that is closing must not keep the others from changing.
                logging.error(f"Error applying the font change to a pop-out: {e}")

    def apply_format_settings(self):
        """Push the formatting bar and preview options, and the entry colours the preview needs, to the main entry
        and every open pop-out."""
        entries = [self.text_field]
        entries += [ui.input for _, ui in self.pop_out_windows.values() if hasattr(ui, 'input')]
        for entry in entries:
            entry.set_preview_enabled(self.format_preview_enabled)
            entry.set_emoji_suggestions(self.emoji_autocomplete_enabled)
            entry.set_preview_colors(self.entry_fg, self.entry_bg)
            if entry.format_bar is not None:
                entry.format_bar.setVisible(self.format_bar_enabled)
        action = getattr(self.master, 'colors_format_bar_action', None)
        if action is not None and action.isChecked() != self.format_bar_enabled:
            action.blockSignals(True)  # Only the check mark changes. set_format_bar already ran, or the file did.
            action.setChecked(self.format_bar_enabled)
            action.blockSignals(False)

    def toggle_format_bar(self):
        """The shortcut: show the formatting buttons if hidden, hide them if shown."""
        self.set_format_bar(not self.format_bar_enabled)

    def set_format_bar(self, visible):
        """Show or hide the formatting buttons now, and remember the choice in ``gui_config.ini``."""
        visible = bool(visible)
        self.format_bar_enabled = visible
        self.apply_format_settings()
        path = os.path.join(G_CONFIG_DIR, 'gui_config.ini')
        try:
            try:
                with open(path, encoding='utf-8', newline='') as handle:
                    text = handle.read()
            except FileNotFoundError:
                text = ''
            write_text_atomically_sync(path, set_ini_value(text, 'Entry', 'format_bar', 'true' if visible else 'false'),
                                       newline='')  # The text was read with its own line endings
        except (OSError, UnicodeError) as e:
            logging.error(f"Could not save the formatting buttons setting: {e}")

    def apply_format_shortcuts(self):
        """Push the formatting shortcuts to the main entry and every open pop-out."""
        entries = [self.text_field]
        entries += [ui.input for _, ui in self.pop_out_windows.values() if hasattr(ui, 'input')]
        for entry in entries:
            entry.set_format_shortcuts(self.shortcut_keys)
        for _, ui in self.pop_out_windows.values():
            if hasattr(ui, 'set_bar_shortcut'):
                ui.set_bar_shortcut(self.shortcut_keys.get('toggle_format_bar', ''))

    def apply_spellcheck_settings(self):
        """Push the spell check options to the main entry and every open pop-out."""
        entries = [self.text_field]
        entries += [ui.input for _, ui in self.pop_out_windows.values() if hasattr(ui, 'input')]
        for entry in entries:
            entry.spell.set_language(self.spellcheck_language)
            entry.set_spell_enabled(self.spellcheck_enabled)

    def reload_macros(self):
        loop = current_loop()
        spawn(self.irc_client.update_available_macros(), loop=loop)
