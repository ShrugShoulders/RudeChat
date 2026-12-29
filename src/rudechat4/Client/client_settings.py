"""Reading a server's config file, at start and on reload. Mixed into ``RudeChatClient``."""
import configparser
import logging
import os

from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_common import normalize_note_color
from rudechat4.Client.rude_auto_away import AutoAway
from rudechat4.Util import config_store
from rudechat4.Util.background import spawn
from rudechat4.Util.proxy import PROXY_NONE, check_proxy_settings
from rudechat4.Util.rude_logger import enable_debug_logging


class SettingsMixin:
    """Reading a server's config file, at start and on reload."""

    _MISSING = object()

    # (attribute, option, kind, default) read once when the client is created.
    # kind is 'str', 'int' or 'bool'. An option with no default must be in the file.
    _STARTUP_SETTINGS = (
        ('server', 'server', 'str', _MISSING),
        ('port', 'port', 'int', _MISSING),
        ('ssl_enabled', 'ssl_enabled', 'bool', _MISSING),
        ('nickname', 'nickname', 'str', _MISSING),
        ('fallback_nicknames', 'fallback_nicknames', 'str', ''),
        ('use_nickserv_auth', 'use_nickserv_auth', 'bool', _MISSING),
        ('use_auto_join', 'use_auto_join', 'bool', _MISSING),
        ('auto_rejoin', 'auto_rejoin', 'bool', _MISSING),
        ('sasl_enabled', 'sasl_enabled', 'bool', _MISSING),
        ('sasl_username', 'sasl_username', 'str', None),
        ('sasl_password', 'sasl_password', 'str', None),
        ('sasl_mechanism', 'sasl_mechanism', 'str', 'auto'),
        ('sasl_cert', 'sasl_cert', 'str', ''),
        ('sasl_key', 'sasl_key', 'str', ''),
        ('sasl_ecdsa_key', 'sasl_ecdsa_key', 'str', ''),
        ('server_name', 'server_name', 'str', None),
        ('request_capabilities', 'request_capabilities', 'str', ''),
        ('disabled_capabilities', 'disabled_capabilities', 'str', ''),
        ('znc_connection', 'znc_connection', 'bool', _MISSING),
        ('znc_password', 'znc_password', 'str', None),
        ('server_password', 'server_password', 'str', None),
        ('proxy_type', 'proxy_type', 'str', PROXY_NONE),
        ('proxy_host', 'proxy_host', 'str', ''),
        ('proxy_port', 'proxy_port', 'int', 9050),
        ('proxy_username', 'proxy_username', 'str', ''),
        ('proxy_password', 'proxy_password', 'str', ''),
        ('ignore_cert', 'ignore_cert', 'bool', _MISSING),
        ('cert_fingerprint', 'cert_fingerprint', 'str', ''),
        ('znc_user', 'znc_user', 'str', None),
        ('znc_network', 'znc_network', 'str', ''),
        ('znc_client_id', 'znc_client_id', 'str', ''),
        ('auto_connect_to_networks', 'auto_connect_to_networks', 'bool', _MISSING),
    )

    # The startup options that are read again each time the client connects, so a change made in the config window
    # or the file applies at the next connect or reconnect, with no restart. The name stays as loaded
    # (``server_name`` keys the client and its files), and so does auto-connect, which only matters at start-up.
    _CONNECT_SETTINGS = tuple(row for row in _STARTUP_SETTINGS if row[0] not in ('server_name', 'auto_connect_to_networks'))

    # The same, for the options that /reload and the config window can change while connected.
    _RELOADABLE_SETTINGS = (
        ('use_colors', 'use_irc_colors', 'bool', _MISSING),
        ('display_user_modes', 'display_user_modes', 'bool', _MISSING),
        ('use_auto_away', 'use_auto_away', 'bool', _MISSING),
        ('use_emojis', 'use_emojis', 'bool', _MISSING),
        ('emoji_smileys', 'emoji_smileys', 'bool', True),
        ('emoji_outgoing', 'emoji_outgoing', 'bool', True),
        ('emoji_incoming', 'emoji_incoming', 'bool', False),
        ('use_time_stamp', 'use_time_stamp', 'bool', _MISSING),
        ('show_full_hostmask', 'show_hostmask', 'bool', _MISSING),
        ('show_join_part_quit_nick', 'show_join_part_quit_nick', 'bool', _MISSING),
        ('use_beep_noise', 'use_beep_noise', 'bool', _MISSING),
        ('notify_private_messages', 'notify_private_messages', 'bool', True),
        ('auto_whois', 'auto_whois', 'bool', _MISSING),
        ('custom_sounds', 'custom_sounds', 'bool', _MISSING),
        ('custom_sound_file', 'custom_sound_file', 'str', ''),
        ('private_sound_file', 'private_sound_file', 'str', ''),
        ('highlight_words', 'highlight_words', 'str', ''),
        ('use_logging', 'use_logging', 'bool', _MISSING),
        ('replace_pronouns', 'replace_pronouns', 'bool', _MISSING),
        ('send_ctcp_response', 'send_ctcp_response', 'bool', _MISSING),
        ('green_text', 'green_text', 'bool', _MISSING),
        ('auto_join_invite', 'auto_join_invite', 'bool', _MISSING),
        ('log_on', 'log_on', 'bool', _MISSING),
        ('chathistory_limit', 'chathistory_limit', 'int', 100),
        ('send_typing', 'send_typing', 'bool', True),
        ('show_typing', 'show_typing', 'bool', True),
        ('send_burst', 'send_burst', 'int', 4),
        ('send_interval_ms', 'send_interval_ms', 'int', 1000),
    )

    @staticmethod
    def _load_config(config_file):
        """Read a server's settings over the template defaults.

            Raises:
                ValueError: The file is missing or cannot be parsed. The message names the file.
        """
        try:
            if not config_store.server_exists(config_file):
                raise ValueError(f"There are no settings for the server '{config_file}'.")
            return config_store.read_server_settings(config_file)
        except configparser.Error as e:
            raise ValueError(f"The config file could not be parsed: {e}")

    @classmethod
    def _read_settings(cls, config, table):
        """Return ``{attribute: value}`` for every row of ``table``, changing nothing on the client.

            Raises:
                ValueError: An option is missing or has a value of the wrong type. The message
                    names the option.
        """
        getters = {'str': config.get, 'int': config.getint, 'bool': config.getboolean}
        values = {}
        for attribute, option, kind, default in table:
            try:
                if default is cls._MISSING:
                    values[attribute] = getters[kind]('IRC', option)
                else:
                    values[attribute] = getters[kind]('IRC', option, fallback=default)
            except configparser.Error:
                raise ValueError(f"The option '{option}' is missing.")
            except ValueError:
                raise ValueError(f"The option '{option}' has an invalid value: {config.get('IRC', option)!r}.")
        return values

    @classmethod
    def _reloadable_settings(cls, config):
        """Parse the options that can change while connected. Nothing is applied until all parse."""
        values = cls._read_settings(config, cls._RELOADABLE_SETTINGS)
        if not 1 <= values['send_burst'] <= 50:
            raise ValueError(f"The option 'send_burst' must be from 1 to 50, not {values['send_burst']}.")
        if not 0 <= values['chathistory_limit'] <= 1000:
            raise ValueError(f"The option 'chathistory_limit' must be from 0 to 1000, not {values['chathistory_limit']}.")
        if not 0 <= values['send_interval_ms'] <= 60000:
            raise ValueError(f"The option 'send_interval_ms' must be from 0 to 60000, not {values['send_interval_ms']}.")
        values['auto_join_channels'] = cls._parse_channel_list(config.get('IRC', 'auto_join_channels', fallback=''))
        values['pronoun_channels'] = cls._parse_channel_list(config.get('IRC', 'pronoun_channels', fallback=''))
        values['mention_note_color'] = normalize_note_color(config.get('IRC', 'mention_note_color'), config_store.server_default('mention_note_color'))
        values['activity_note_color'] = normalize_note_color(config.get('IRC', 'activity_note_color'), config_store.server_default('activity_note_color'))
        return values

    async def read_config(self, config_file):
        """Load a server file into this client.

            The whole file is parsed before anything is applied, so a bad option raises
            ``ValueError`` and leaves the client exactly as it was. The steps after that
            (history, friends, ignore list) can still fail on disk errors; the caller
            should then discard the client.
        """
        config = self._load_config(config_file)
        values = self._read_settings(config, self._STARTUP_SETTINGS)
        name = (values['server_name'] or '').strip()
        if name and rude_ircutil.server_name_problem(name):
            raise ValueError(f"server_name '{values['server_name']}': {rude_ircutil.server_name_problem(name)}")
        unnamed = not name
        if unnamed and not rude_ircutil.server_name_problem(config_file):
            name = config_file  # Its files need a name now, before any of them is read
        values['server_name'] = name or None
        values['proxy_type'] = values['proxy_type'].strip().lower()
        problem = check_proxy_settings(values['proxy_type'], values['proxy_host'], values['proxy_port'])
        if problem:
            raise ValueError(problem)
        values.update(self._reloadable_settings(config))
        values['nickserv_password'] = config.get('IRC', 'nickserv_password') if values['use_nickserv_auth'] else None
        for attribute, value in values.items():
            setattr(self, attribute, value)
        if self.log_on:
            enable_debug_logging()
        self.init_dcc()
        self.match_file_capitals()
        if unnamed and name:
            self.move_server_files(self.server, name)  # Lists an earlier version kept under the address
        await self.load_channel_messages(unnamed=unnamed)
        self.load_playback_time()
        self.load_away_users_from_file()
        self.friends.use_server(self.list_file_key())
        self.load_ignore_list()
        self.load_dm_list()
        self.replace_dms_in_gui()
        self.gui.update_nick_channel_label()
        self.config = config_file
        self.watcher = AutoAway(self.config)
        self.inform_gui()
        if self.log_on:
            logging.info(f"Client config for {self.server_name} Completed")

    @staticmethod
    def _parse_channel_list(raw):
        """Split a comma separated channel list, trimming spaces and dropping blanks."""
        return [channel.strip() for channel in (raw or '').split(',') if channel.strip()]

    def _connection_settings(self, config_file):
        """The connection options in ``config_file`` as ``{attribute: value}``, checked, with nothing applied.

            Raises:
                ValueError: The file is missing or has a bad option.
        """
        config = self._load_config(config_file)
        values = self._read_settings(config, self._CONNECT_SETTINGS)
        values['proxy_type'] = values['proxy_type'].strip().lower()
        problem = check_proxy_settings(values['proxy_type'], values['proxy_host'], values['proxy_port'])
        if problem:
            raise ValueError(problem)
        values['nickserv_password'] = config.get('IRC', 'nickserv_password') if values['use_nickserv_auth'] else None
        return values

    def pending_connection_changes(self, config_file):
        """The names of the connection options whose value in the file differs from the one in use."""
        values = self._connection_settings(config_file)
        return [name for name, value in values.items() if getattr(self, name, None) != value]

    def refresh_connection_settings(self, config_file):
        """Read the connection options from the file again, just before connecting. Returns the names that changed.

            A file that can't be read, or has a bad option, leaves the settings in use and says so, so a
            reconnect still goes ahead with what worked before.
        """
        try:
            values = self._connection_settings(config_file)
        except Exception as e:
            logging.error(f"Could not re-read the connection settings from {config_file}: {e}")
            self.show_text(f"Could not re-read the settings from {os.path.basename(str(config_file))}: {e}\n"
                           "Connecting with the settings already loaded.\n", store=False)
            return []
        changed = [name for name, value in values.items() if getattr(self, name, None) != value]
        for attribute, value in values.items():
            setattr(self, attribute, value)
        if 'server' in changed:
            self.adopt_history()
        if changed:
            self.show_text("Using the new connection settings: " + ", ".join(changed) + "\n", store=False)
        return changed

    def reload_config(self, config_file):
        """Apply the changeable options from a server file.

            Connection options (address, port, SSL, certificates, proxy, login) are not applied to a live
            connection. They are read again at the next connect, and the user is told how to do that now.

            Raises:
                ValueError: The file is missing or has a bad option. Nothing is changed then.
        """
        config = self._load_config(config_file)
        pending = []
        try:
            pending = self.pending_connection_changes(config_file) if self.is_connected else []
        except ValueError as e:
            self.show_text(f"The connection settings in {os.path.basename(str(config_file))} have a problem: {e}\n", store=False)
        for attribute, value in self._reloadable_settings(config).items():
            setattr(self, attribute, value)
        if pending:
            name = self.server_name or self.server
            note = (f"Connection settings changed for {name}: {', '.join(pending)}. "
                    f"They apply the next time it connects. Type /reconnect {name} to apply them now.\n")
            self.add_server_message(note, in_view=self.gui.irc_client is self)
            if self.gui.irc_client is self:
                self.show_text(note, store=False)

        self.watcher = AutoAway(self.config)
        self.watcher.reload_config()
        self.gui.update_nick_channel_label()
        self.join_new_channels()

    def join_new_channels(self):
        """After the settings are saved, join what was added to the auto join list."""
        if not self.use_auto_join or self.znc_connection:  # As at connect: ZNC keeps its own channels joined
            return
        joined = {self.casefold(name) for name in self.joined_channels}  # #Foo and #foo are one channel
        for entry in self.auto_join_channels:
            channel, key = rude_ircutil.split_channel_key(entry)
            if self.casefold(channel) not in joined:
                spawn(self.join_channel(channel, key), loop=self.loop)
                self.start_who_task()  # The running WHO task picks the new channel up by itself
