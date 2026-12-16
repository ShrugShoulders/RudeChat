#!/usr/bin/env python3
import codecs
import contextvars
from rudechat4.shared_imports import *
from rudechat4.Util.background import spawn
from rudechat4.Util.send_limiter import SendLimiter
from rudechat4.Util.atomic_write import write_text_atomically, write_text_atomically_sync, touch_private, open_private
from rudechat4.Util.rude_formatter import escape_color_codes
from rudechat4.Util import emoji_filter
from rudechat4.Util.rude_log_writer import write_line as write_log_line, log_file_path
from rudechat4.global_variables import *

from rudechat4.Client.rude_auto_away import AutoAway
from rudechat4.Client.rude_friends import RudeFriends
from rudechat4.Client.rude_mock import RudeMock
from rudechat4.Client.rude_pronouns import replace_pronouns
from rudechat4.Client import rude_sasl
from rudechat4.Client import rude_ircutil
from rudechat4.Client.rude_dcc_client import DccClientMixin
from rudechat4.Util.event_loop import current_loop
from rudechat4.Util import shortcuts
from rudechat4.Util.proxy import connect_through_proxy, check_proxy_settings, PROXY_NONE

from rudechat4.Util.rude_logger import configure_logging, enable_debug_logging
from rudechat4.Util.server_defaults import layered_server_config, server_default

import functools
import unicodedata
import http.client
import urllib.parse

_HEX_COLOR_RE = re.compile(r'^[0-9a-fA-F]{6}$')

def normalize_note_color(value, default):
    """Return a color as lowercase '#rrggbb', the same form QColor.name() gives.

    The highlight code compares these strings with QColor.name(), so named colors
    ('red') and capitalised hex ('#FF0000') must be converted. Invalid values use the default.
    """
    color = QColor(str(value).strip())
    if not color.isValid():
        color = QColor(default)
    return color.name()

@functools.lru_cache(maxsize=1024)
def _ansi_color_start(hex_color):
    """Return the 24-bit ANSI start sequence for a hex colour, or None if it isn't six hex digits."""
    hex_color = str(hex_color).lstrip('#')
    if not _HEX_COLOR_RE.match(hex_color):
        return None
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return f"\x1b[38;2;{r};{g};{b}m"

@functools.lru_cache(maxsize=256)
def _mention_regex(nicks):
    """One regex that matches any of ``nicks`` (lowercase, longest first) as a whole word."""
    alternation = "|".join(re.escape(n) for n in nicks)
    return re.compile(r'(?<![./])\b(?:' + alternation + r')\b(?![./])', re.IGNORECASE)

# Set while a command typed in a pop-out window runs: (channel, window). The command then acts on
# that channel and writes its output to that window, not to the channel selected in the main window.
# Each asyncio task copies the context when it is created, so two windows never see each other's value.
_pop_out_context = contextvars.ContextVar("pop_out_context", default=None)


class UploadError(Exception):
    """An upload failed. The message is shown to the user."""


class RudeChatClient(DccClientMixin):
    def __init__(self, server_text_widget, entry_widget, master, gui):
        self.master = master
        self.entry_widget = entry_widget
        self.server_text_widget = server_text_widget
        self.gui = gui
        self._rx_leftover = ""  # Unprocessed text handed from the welcome loop to the main receive loop
        self.nicknamelen = 16
        self.chan_limit = 250
        self.channellen = 50
        self.topiclen = 390
        self.current_channel = ''
        self.nickname = ''
        self.display_user_modes = True 
        self.chantypes = ['#', '&']
        self.joined_channels = []
        self.motd_lines = []
        self.ignore_list = []
        self._nick_color_index = None  # (colors dict, its length, {lowercase nick: key}), see ansi_color_nickname
        self._mention_nick_cache = {}  # channel -> (users and mode symbols it was built from, lowercase nicks)
        self.detached_channels = []
        self.mode_values = []
        self.dm_list = []
        self.cap_who_for_chan = []
        self.ping_threads = []
        self.chanmodes = {'list': ['e', 'I', 'b', 'q'], 'parameter': ['k'], 'setting': ['f', 'l', 'j'], 'no_parameter': ['C', 'F', 'L', 'M', 'P', 'Q', 'R', 'S', 'T', 'c', 'g', 'i', 'm', 'n', 'p', 'r', 's', 't', 'u', 'z']}
        self.away_users_dict = {}
        self.motd_dict = {}
        self.ctcp_replies = {}  # folded sender -> times (monotonic) of recent replies to them
        self.ctcp_reply_times = []  # times of recent replies to anyone
        self.channel_messages = {}
        self.channel_users = {}
        self.user_modes = {}
        self.names_pending = set()  # Channels whose NAMES reply has started (353) and not ended (366).
        self.mode_to_symbol = {'o': '@', 'v': '+'}
        self.whois_data = {}
        self.who_user_data = {}
        self.solicited = {}  # reply group -> time until which its replies are shown in the chat
        self.channel_keys = {}  # folded channel name -> key, so a rejoin after a kick or reconnect can use it
        self.pending_join_keys = {}  # folded channel name -> key sent with a JOIN the server has not answered yet
        self.user_hostmasks = {}  # nickname -> (username, host), from names, JOIN, messages and NICK
        self.highlighted_channels = {}
        self.mentions = {}
        self.ASCII_ART_MACROS = {}
        self.tasks = {}
        self.account_cache = {}
        self.ctcp_pings = {}  # Lower-case nick -> (token we sent, time we sent it), for /ping <nick>.
        self.whois_executed = set()
        self.away_notified = set()
        self.config = ''
        self.reader = None
        self.writer = None
        self.ping_start_time = None
        self.who_user_request = False
        self.whois_user_request = False
        self.isupport_flag = False
        self.loop_running = True
        self.away_notify = False
        self.extended_join = False
        self.account_notify = False
        self.who_for_chan_complete = False
        self.whois_gathering_complete = False
        self.is_connected = False
        self.disconnect_requested = False
        self.reconnecting = False  # True while reconnect() is working, so /disconnect can still stop it
        self.connecting = False  # True while create_tasks is connecting, so a second /connect is refused
        self.user_send_failed = False  # Set when a line the user typed could not be sent; the GUI then keeps the text
        self.loop = current_loop()
        self.time_zone = get_localzone()
        configure_logging()
        self.friends = RudeFriends()
        self.friends.fold = self.casefold  # Follows the server's CASEMAPPING once ISUPPORT arrives
        self.sasl_cert_loaded = False
        self.cap_reset()
        self.sasl_reset()

    _MISSING = object()

    # (attribute, option, kind, default) read once when the client is created.
    # kind is 'str', 'int' or 'bool'. An option with no default must be in the file.
    _STARTUP_SETTINGS = (
        ('server', 'server', 'str', _MISSING),
        ('port', 'port', 'int', _MISSING),
        ('ssl_enabled', 'ssl_enabled', 'bool', _MISSING),
        ('nickname', 'nickname', 'str', _MISSING),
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
        ('znc_connection', 'znc_connection', 'bool', _MISSING),
        ('znc_password', 'znc_password', 'str', None),
        ('server_password', 'server_password', 'str', None),
        ('proxy_type', 'proxy_type', 'str', PROXY_NONE),
        ('proxy_host', 'proxy_host', 'str', ''),
        ('proxy_port', 'proxy_port', 'int', 9050),
        ('proxy_username', 'proxy_username', 'str', ''),
        ('proxy_password', 'proxy_password', 'str', ''),
        ('ignore_cert', 'ignore_cert', 'bool', _MISSING),
        ('znc_user', 'znc_user', 'str', None),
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
        ('auto_whois', 'auto_whois', 'bool', _MISSING),
        ('custom_sounds', 'custom_sounds', 'bool', _MISSING),
        ('use_logging', 'use_logging', 'bool', _MISSING),
        ('replace_pronouns', 'replace_pronouns', 'bool', _MISSING),
        ('send_ctcp_response', 'send_ctcp_response', 'bool', _MISSING),
        ('green_text', 'green_text', 'bool', _MISSING),
        ('auto_join_invite', 'auto_join_invite', 'bool', _MISSING),
        ('log_on', 'log_on', 'bool', _MISSING),
        ('send_burst', 'send_burst', 'int', 4),
        ('send_interval_ms', 'send_interval_ms', 'int', 1000),
    )

    @staticmethod
    def _load_config(config_file):
        """Read a server file over the template defaults.

            Raises:
                ValueError: The file is missing or cannot be parsed. The message names the file.
        """
        if not os.path.isfile(config_file):
            raise ValueError(f"The config file {config_file} does not exist.")
        try:
            return layered_server_config(config_file)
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
        if not 0 <= values['send_interval_ms'] <= 60000:
            raise ValueError(f"The option 'send_interval_ms' must be from 0 to 60000, not {values['send_interval_ms']}.")
        values['auto_join_channels'] = cls._parse_channel_list(config.get('IRC', 'auto_join_channels', fallback=''))
        values['pronoun_channels'] = cls._parse_channel_list(config.get('IRC', 'pronoun_channels', fallback=''))
        values['mention_note_color'] = normalize_note_color(config.get('IRC', 'mention_note_color'), server_default('mention_note_color'))
        values['activity_note_color'] = normalize_note_color(config.get('IRC', 'activity_note_color'), server_default('activity_note_color'))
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
        await self.load_channel_messages()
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
            self.add_server_message(note)
            if self.gui.irc_client is self:
                self.show_text(note, store=False)

        self.watcher = AutoAway(self.config)
        self.watcher.reload_config()
        self.gui.update_nick_channel_label()
        self.join_new_channels()

    def join_new_channels(self):
        for entry in self.auto_join_channels:
            channel, key = rude_ircutil.split_channel_key(entry)
            if channel not in self.joined_channels:
                spawn(self.join_channel(channel, key), loop=self.loop)
                self.start_who_task()  # The running WHO task picks the new channel up by itself

    def update_away_status(self):
        for nickname, away_message in self.away_users_dict.items():
            # Create the away status message
            away_status = f"Away: {away_message}"

            # Check if the user is already in who_user_data
            if nickname in self.who_user_data:
                user_details = self.who_user_data[nickname]
                user_details['status'] = away_status  # Update the status with away message

    async def whois_worker(self):
        if self.auto_whois:
            while True:
                try:
                    for nickname in list(self.away_users_dict.keys()):
                        away_message = self.away_users_dict.get(nickname, "")

                        if not away_message:
                            if self.log_on:
                                logging.info(f"Sending WHOIS for {nickname}")
                            await self.cmd_whois(nickname)
                            await asyncio.sleep(5)
                    break
                except RuntimeError:
                    logging.error("whois_worker Error: dictionary changed size during iteration. Retrying...")
                    await asyncio.sleep(1)
        else:
            return

    async def send_who(self, target):
        if self.account_notify:
            await self.send_message(f"WHO {target} %nuhsrcdfa")
        else:
            await self.send_message(f"WHO {target}")
        return

    def inform_gui(self):
        if self.server_name not in self.gui.popped_out_channels:
            self.gui.popped_out_channels[self.server_name] = []

    def save_away_users_to_file(self):
        file_path = os.path.join(G_CONFIG_DIR, f'{self.server_name}_away_users.json')

        # Written as a whole file or not at all, so a crash mid-save can't leave it cut short.
        try:
            write_text_atomically_sync(file_path, json.dumps(self.away_users_dict, indent=4), private=True)
        except OSError as e:
            logging.error(f"Could not save {file_path}: {e}")

    def load_away_users_from_file(self):
        file_path = os.path.join(G_CONFIG_DIR, f'{self.server_name}_away_users.json')

        # A missing, unreadable or damaged file means no one is known to be away. It must not stop the server loading.
        try:
            with open(file_path, 'r', encoding='utf-8') as file:
                loaded = json.load(file)
        except FileNotFoundError:
            loaded = {}
        except (OSError, ValueError) as e:  # ValueError covers bad JSON and bytes that are not UTF-8.
            logging.error(f"Could not read {file_path}: {e}. Starting with no away users.")
            loaded = {}
        if not isinstance(loaded, dict):
            logging.error(f"{file_path} does not hold a nickname to away message table. Starting with no away users.")
            loaded = {}
        self.away_users_dict = {str(nick): message if isinstance(message, str) else "" for nick, message in loaded.items()}

        # Check if self.nickname is in the dictionary and remove it
        if self.nickname in self.away_users_dict:
            del self.away_users_dict[self.nickname]

    @property
    def is_away(self):
        """True while our own nickname is marked away. The away list is the only record of it."""
        return self.nickname in self.away_users_dict

    def away_clean(self):
        if self.nickname in self.away_users_dict:
            del self.away_users_dict[self.nickname]

    async def load_channel_messages(self):
        file_path = os.path.join(G_CONFIG_DIR, f'channel_messages_{self.server_name}.json')
        try:
            async with aiofiles.open(file_path, 'r') as file:
                file_content = await file.read()
                if file_content:
                    self.channel_messages = json.loads(file_content)
                else:
                    self.channel_messages = {}
        except (FileNotFoundError, json.JSONDecodeError):
            self.channel_messages = {}

    async def save_all_client_channel_messages(self):
        """Save every client's history at the same time, each with a 5 second limit."""
        async def save_one(client):
            try:
                await asyncio.wait_for(client.save_channel_messages(), timeout=5.0)
            except Exception as e:
                logging.error(f"Failed to save channel messages for {getattr(client, 'server_name', 'unknown')}: {e}")

        await asyncio.gather(*(save_one(client) for client in list(self.gui.clients.values()) if client))

    async def save_channel_messages(self):
        file_path = os.path.join(G_CONFIG_DIR, f'channel_messages_{self.server_name}.json')
        temp_path = file_path + '.tmp'

        # One lock per server name, shared by every client, so saves of the same file never overlap.
        # It is released on any exit, including a cancelled wait_for at shutdown.
        async with self.gui.save_lock(self.server_name):
            try:
                # Read existing data
                existing_messages = {}
                if os.path.exists(file_path):
                    try:
                        async with aiofiles.open(file_path, 'r') as file:
                            existing_messages = json.loads(await file.read())
                    except json.JSONDecodeError:
                        logging.error("JSON decode error occurred, initializing with an empty dictionary.")
                        existing_messages = {}

                # Update existing data with new channel messages
                existing_messages.update(self.channel_messages)

                # A DCC chat (a tab named =nick) can't be reopened, so its lines are not kept in the history file.
                for server_chats in existing_messages.values():
                    if isinstance(server_chats, dict):
                        for name in [name for name in server_chats if name.startswith("=")]:
                            del server_chats[name]

                # Write to a temp file, then swap it in, so a failed or cancelled save leaves the old file intact
                touch_private(temp_path)  # The history holds private messages. Only the owner may read the file.
                async with aiofiles.open(temp_path, 'w') as file:
                    await file.write(json.dumps(existing_messages, indent=2))
                os.replace(temp_path, file_path)

            except Exception as e:
                logging.error(f"Error occurred while saving channel messages: {e}")

    async def connect(self, config_file):
        await self.connect_to_server(config_file)
        await self.send_initial_commands()
        await self.wait_for_welcome(config_file)

    async def open_stream(self, context, timeout):
        """Open the connection to the server, through the proxy when one is set.

        The proxy is never skipped: a failure raises, so a reconnect cannot quietly go direct.
        """
        if self.proxy_type == PROXY_NONE:
            return await asyncio.wait_for(
                asyncio.open_connection(self.server, self.port, ssl=context), timeout=timeout)
        sock = await asyncio.to_thread(
            connect_through_proxy, self.proxy_type, self.proxy_host, self.proxy_port,
            self.server, self.port, self.proxy_username, self.proxy_password, timeout)
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(
                    sock=sock, ssl=context, server_hostname=self.server if context else None),
                timeout=timeout)
        except BaseException:
            sock.close()
            raise

    async def connect_to_server(self, config_file):
        TIMEOUT = 256  # seconds
        self.show_text(f'Connecting to server: {self.server}:{self.port}\n')
        if self.proxy_type != PROXY_NONE:
            self.show_text(f'Using the {self.proxy_type} proxy at {self.proxy_host}:{self.proxy_port}\n')
        self.sasl_cert_loaded = False
        self.refresh_connection_settings(config_file)

        # Close this client's previous socket (if any) before opening a new one.
        await self.close_connection()

        try:
            if self.ssl_enabled:
                if not self.ignore_cert:
                    # python.org / PyInstaller builds on macOS often ship no CA
                    # bundle, so load certifi's explicitly when available.
                    try:
                        import certifi
                        context = ssl.create_default_context(
                            ssl.Purpose.SERVER_AUTH, cafile=certifi.where())
                    except ImportError:
                        context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
                    context.check_hostname = True
                    context.verify_mode = ssl.CERT_REQUIRED
                    self.load_sasl_client_cert(context)
                    self.reader, self.writer = await self.open_stream(context, TIMEOUT)
                elif self.ignore_cert:
                    context = ssl.create_default_context()
                    context.check_hostname = False
                    context.verify_mode = ssl.CERT_NONE
                    self.load_sasl_client_cert(context)
                    self.reader, self.writer = await self.open_stream(context, TIMEOUT)
            else:
                self.reader, self.writer = await self.open_stream(None, TIMEOUT)

            # A ZNC login sends the ZNC password. Any other server gets the connection password, if there is one.
            password = self.znc_password if self.znc_connection else self.server_password
            if password:
                await self.send_message(f'PASS {password}')

        except (asyncio.TimeoutError, OSError) as e:
            if isinstance(e, asyncio.TimeoutError):
                reason = "Connection timeout. Please try again later."
            else:
                reason = f"{type(e).__name__}: {e}"
            self.show_text(f"Could not connect to {self.server}:{self.port} ({reason})\n")
            logging.error(f"Could not connect to {self.server}:{self.port}: {reason}")
            await self.close_connection()
            raise ConnectionError(f"Could not connect to {self.server}:{self.port}: {reason}") from e

    async def send_initial_commands(self):
        self.show_text(f'Sent client registration commands.\n')
        self.cap_reset()
        self.sasl_reset()

        # Start capability negotiation
        await self.send_message('CAP LS 302')

        if self.znc_connection:
            await self.send_message(f'NICK {self.znc_user}')
            await self.send_message(f'USER {self.znc_user} 0 * :{self.znc_user}')
        elif not self.znc_connection:
            self.restore_base_nickname()
            await self.send_message(f'NICK {self.nickname}')
            await self.send_message(f'USER {self.nickname} 0 * :{self.nickname}')

    async def wait_for_welcome(self, config_file):
        try:
            await self._await_welcome_message()
            return  # Successfully connected and received 001
        except (OSError, ConnectionError) as e:
            logging.error(f"Error occurred in wait_for_welcome: {e}.\n")
            self.show_text(f"Connection lost during registration: {e}\n")
            raise

    # A nickname taken during registration is replaced by the real one plus a number.
    NICK_TRIES = 10
    _nick_base = None   # The nickname before any number was added
    _nick_last = None   # The last nickname this client invented
    _nick_tries = 0

    def restore_base_nickname(self):
        """Start a new registration from the real nickname if the last one was a number-suffixed stand-in."""
        if self._nick_base is not None and self.nickname == self._nick_last:
            self.nickname = self._nick_base
        self._nick_base = self._nick_last = None
        self._nick_tries = 0

    async def handle_nickname_conflict(self, tokens):
        """The server refused the nickname (433, 436, 437) during registration. Try the real one plus a number.

        The number always goes onto the original nickname, so repeated conflicts don't pile digits up.
        The result fits NICKLEN. When the server shows a shorter nick than the one sent, it cut it,
        so its length is the limit. The same nickname is never sent twice in a row, and after
        ``NICK_TRIES`` tries the connect fails instead of sending NICK until the timeout.
        """
        try:
            rejected = tokens.params[1] if len(tokens.params) > 1 else self.nickname
            if self._nick_base is None:
                self._nick_base = self._nick_last = self.nickname
            self._nick_tries += 1
            if self._nick_tries > self.NICK_TRIES:
                raise ConnectionError(f"Could not find a free nickname after {self.NICK_TRIES} tries. Pick another nickname.")

            limit = max(1, self.nicknamelen)
            if len(rejected) < len(self._nick_last):
                limit = max(1, min(limit, len(rejected)))
            new_nickname = self._nick_last
            for _ in range(50):
                suffix = str(random.randint(1, 99))
                new_nickname = self._nick_base[:max(1, limit - len(suffix))] + suffix
                if new_nickname not in (self._nick_last, rejected):
                    break
            await self.send_message(f'NICK {new_nickname}')
            self.nickname = self._nick_last = new_nickname
            self.show_text(f"Nickname already in use. Changed nickname to: {self.nickname}\n")
        except OSError:
            raise  # A ConnectionError ends the connect attempt.
        except Exception as e:
            logging.error(f"Error in handle_nickname_conflict: {e}")

    async def automatic_join(self):
        if self.use_auto_join:
            for entry in self.auto_join_channels:
                channel, key = rude_ircutil.split_channel_key(entry)
                await self.join_channel(channel, key)
                await asyncio.sleep(0.1)

    def server_message_handler(self, tokens):
        try:
            if len(tokens.params) > 3:
                params_combined = ' '.join(tokens.params[1:])
                self.add_server_message(params_combined + "\n")
            elif len(tokens.params) == 3:
                params_combined = ' '.join(tokens.params[1:])
                self.add_server_message(params_combined + "\n")
            else:
                data = tokens.params[1]
                self.add_server_message(data + "\n")
        except Exception as e:
            logging.error(f"Error in server_message_handler: {e}")

    def join_znc_channel(self, tokens):
        channel = tokens.params[0]
        user_info = tokens.hostmask.nickname
        if user_info != self.nickname:
            self.prtcl_JOIN(tokens)
            return

        # Check if the server entry exists
        if self.server not in self.channel_messages:
            self.channel_messages[self.server] = {}

        # Add the channel entry if it doesn't exist
        if channel not in self.channel_messages[self.server]:
            self.channel_messages[self.server][channel] = []

        # Check if the channel is already in the list of joined channels
        if channel not in self.joined_channels:
            self.joined_channels.append(channel)
            self.update_gui_channel_list()

    async def _await_welcome_message(self):
        """Read server lines during registration until the client is ready.

        Non-ZNC connections finish, join the auto-join channels and return
        once the server has sent 001, 005 and the end of the MOTD (376 or
        422), and authentication (SASL or NickServ) has finished or failed.
        ZNC connections keep their own buffering and sync-timer logic.

        Any text read but not processed when this returns is stored in
        ``self._rx_leftover`` so the main receive loop sees it.
        """
        self.show_text(f'Waiting for welcome message from the server.\n')
        buffer = ""
        sync = True
        got_001 = False
        got_005 = False
        motd_received = False
        sasl_authenticated = False
        sasl_failed = False
        logged_in = False
        nickserv_done = False
        nickserv_sent_at = None
        znc_connected = False
        znc_nick_adopted = False
        count_366 = 0
        got_topic = 0
        last_366_time = None
        TIMEOUT_SECONDS = 0.30
        MAX_WAIT_TIME = 60
        READ_TIMEOUT = 5  # seconds without data before the periodic checks run
        NICKSERV_WAIT = 5  # seconds to wait for NickServ to answer before joining anyway
        NICKSERV_DONE_WORDS = (
            "identified", "recognized", "recognised", "password accepted",
            "invalid password", "incorrect password", "isn't registered",
            "is not registered", "not a registered",
        )
        PRIVMSGTOKENS = []
        NAMESTOKENS = []
        TOPICTOKENS = []

        start_time = asyncio.get_running_loop().time()

        async def process_PRIVMSG_tokens(PRIVMSGTOKENS):
            self.show_text(f'\n\x0307\x02Processing Tokens\x0F\n')
            for tokens in PRIVMSGTOKENS:
                await self.prtcl_PRIVMSG(tokens, znc_privmsg=True)
            self.show_text(f'\x0303\x02DONE!\x0F\n')
            await self.send_message('CAP REQ :away-notify')
            await self.send_message('CAP REQ :account-notify')
            await self.send_message('CAP REQ :extended-join')
            await self.send_message("AWAY")
            await asyncio.sleep(0.8)
            self.clear_chat_if_displayed()
            self.show_art_if_displayed()
            self.gui.scroll_on_channel_click()

        def reset_timer(symbol):
            nonlocal last_366_time
            nonlocal sync
            if not self.use_auto_join:
                last_366_time = time.time()
                if motd_received:
                    if sync:
                        self.show_text(f'\n\x0307\x02Syncing with ZNC\x0F\n')
                        sync = False

        def check_timeout():
            nonlocal last_366_time
            if not self.use_auto_join:
                if last_366_time is None:
                    return False
                return time.time() - last_366_time > TIMEOUT_SECONDS

        async def finish():
            """Auto-join (if enabled), clear away status and reset the chat window."""
            if self.use_auto_join:
                await self.automatic_join()
            await self.monitor_start()
            await self.send_message("AWAY")
            self.clear_chat_if_displayed()
            self.show_art_if_displayed()
            self.gui.scroll_on_channel_click()

        def auth_done():
            """True once SASL or NickServ has finished, failed, or isn't in use."""
            if self.sasl_enabled:
                return sasl_authenticated or sasl_failed or self.sasl_gave_up
            if self.use_nickserv_auth:
                if logged_in or nickserv_done:
                    return True
                return nickserv_sent_at is not None and time.time() - nickserv_sent_at > NICKSERV_WAIT
            return True

        async def try_finish():
            """Finish a non-ZNC registration as soon as every step is done."""
            if self.znc_connection:
                return False
            if got_001 and got_005 and motd_received and auth_done():
                await finish()
                return True
            return False

        async def replay_znc_sync():
            for token in TOPICTOKENS:
                self.bprtcl_topic(token)
            for tokens in NAMESTOKENS:
                self.prtcl_353(tokens) if tokens.command == '353' else self.prtcl_366(tokens)
            await process_PRIVMSG_tokens(PRIVMSGTOKENS)

        try:
            while True:
                # While a ZNC sync is winding down, poll at the sync timeout instead of the long default.
                read_timeout = TIMEOUT_SECONDS if (self.znc_connection and last_366_time is not None) else READ_TIMEOUT
                try:
                    data = await asyncio.wait_for(self.reader.read(4096), read_timeout)
                except asyncio.TimeoutError:
                    data = None  # Nothing arrived. Fall through to the periodic checks below.

                if data is not None:
                    if not data:
                        raise ConnectionError("Connection lost while waiting for the welcome message.")

                    buffer += self.decode_received(data)
                    if rude_ircutil.drop_runaway(buffer) != buffer:
                        logging.error("Dropped a run of data with no line break while waiting for the welcome message.")
                        buffer = ""
                    while "\n" in buffer:
                        line, buffer = rude_ircutil.split_line(buffer)
                        try:
                            tokens = irctokens.tokenise(line)
                        except (ValueError, IndexError) as e:
                            # A blank or malformed line must not abort registration.
                            logging.error(f"Skipping unparsable line during registration: {e} line: {line!r}")
                            continue
                        if check_timeout():
                            # Timeout occurred
                            if self.znc_connection:
                                for token in TOPICTOKENS:
                                    self.bprtcl_topic(token)
                                for tokens in NAMESTOKENS:
                                    self.prtcl_353(tokens) if tokens.command == '353' else self.prtcl_366(tokens)
                                await process_PRIVMSG_tokens(PRIVMSGTOKENS)
                                return

                        try:
                            match tokens.command:
                                case "WALLOPS": await self.bprtcl_to_server(tokens)
                                case "ACCOUNT": self.prtcl_ACCOUNT(tokens)
                                case "AWAY": self.prtcl_AWAY(tokens)
                                case "NOTICE":
                                    self.gui.scroll_on_channel_click()
                                    invalid_password = self.prtcl_NOTICE(tokens)
                                    sender = tokens.hostmask.nickname.lower() if tokens.hostmask else ""
                                    if sender == "nickserv" and nickserv_sent_at is not None:
                                        text = tokens.params[1].lower() if len(tokens.params) > 1 else ""
                                        if invalid_password or any(word in text for word in NICKSERV_DONE_WORDS):
                                            nickserv_done = True
                                    if invalid_password and self.znc_connection:
                                        await finish()
                                        return
                                case "CAP": await self.prtcl_CAP(tokens)
                                case "AUTHENTICATE":
                                    self.show_text("Handling AUTHENTICATE message\n")
                                    await self.prtcl_AUTHENTICATE(tokens)
                                case "903":
                                    self.show_text("Handling SASL successful message\n")
                                    await self.prtcl_903()
                                    sasl_authenticated = True
                                    if self.znc_connection and logged_in and got_005 and motd_received:
                                        await finish()
                                        return
                                case "907":
                                    self.show_text("The server says you are already authenticated.\n")
                                    sasl_authenticated = True
                                    if self.sasl_enabled:
                                        await self.cap_end()
                                case "908":
                                    self.sasl_update_server_mechs(tokens)
                                case "902" | "904" | "905" | "906":
                                    if not await self.sasl_try_next(tokens):
                                        # SASL failed. Without CAP END the server never finishes registration.
                                        sasl_failed = True
                                        reason = tokens.params[-1] if len(tokens.params) > 1 else ""
                                        self.show_text(f"SASL authentication failed ({tokens.command}). {reason}\n")
                                        if self.sasl_enabled:
                                            await self.cap_end()
                                case "001":
                                    self.is_connected = True
                                    # The server may have cut the nick to NICKLEN or changed it, so take the one it welcomed.
                                    welcomed = tokens.params[0] if tokens.params else ""
                                    if welcomed and welcomed != "*" and welcomed != self.nickname:
                                        await self.change_nickname(welcomed, is_from_token=True)
                                    if self.znc_connection:
                                        reset_timer("")
                                    self.show_text(f'Connected to the server: {self.server}:{self.port}\n')
                                    got_001 = True
                                    self.gui.scroll_on_channel_click()
                                    self.gui.master.chat_upload_file_action.setEnabled(True)
                                    self.gui.text_field.setPlaceholderText("Type here...")
                                case "002" | "003" | "004":
                                    if self.znc_connection:
                                        reset_timer("")
                                    self.server_message_handler(tokens)
                                case "005":
                                    if self.znc_connection:
                                        reset_timer("")
                                    self.prtcl_005(tokens)
                                    self.isupport_flag = True
                                    got_005 = True
                                    self.gui.scroll_on_channel_click()
                                case "251" | "252" | "253" | "254" | "255" | "265":
                                    self.server_message_handler(tokens)
                                    reset_timer("")
                                case "311" | "312" | "313" | "317" | "319" | "301" | "671" | "338" | "318" | "330" | "310" | "320" | "335" | "275" | "276":
                                    await self.bprtcl_whois_replies(tokens)
                                    reset_timer("")
                                case "PART": self.prtcl_PART(tokens)
                                case "QUIT": self.prtcl_QUIT(tokens)
                                case "NICK":
                                    # ZNC tells the client its network nickname with a NICK from the one the client logged in with.
                                    # Only that one line, once, is about you. Anyone else's change is an ordinary NICK.
                                    source_nick = tokens.hostmask.nickname if tokens.hostmask else ""
                                    login_nick = getattr(self, "znc_user", None) or ""
                                    if (self.znc_connection and not znc_nick_adopted and source_nick and login_nick
                                            and self.casefold(source_nick) == self.casefold(login_nick)
                                            and self.casefold(source_nick) != self.casefold(self.nickname)):
                                        await self.change_nickname(tokens.params[0], is_from_token=True)
                                        self.away_clean()
                                        znc_nick_adopted = True
                                    else:
                                        await self.prtcl_NICK(tokens)
                                case "JOIN":
                                    if self.znc_connection:
                                        self.join_znc_channel(tokens)
                                        reset_timer("#")
                                case "PRIVMSG":
                                    if self.znc_connection:
                                        PRIVMSGTOKENS.append(tokens)
                                        reset_timer("")
                                    else:
                                        await self.prtcl_PRIVMSG(tokens)
                                case "MODE": self.prtcl_MODE(tokens)
                                case "305" | "306": pass
                                case "328": await self.bprtcl_to_server(tokens)
                                case "332" | "333" | "TOPIC":
                                    got_topic += 1
                                    if not self.use_auto_join:
                                        TOPICTOKENS.append(tokens)
                                        reset_timer("")
                                    else:
                                        self.bprtcl_topic(tokens)
                                case "353":  # NAMES list
                                    if not self.use_auto_join:
                                        NAMESTOKENS.append(tokens)
                                        reset_timer("")
                                    else:
                                        self.prtcl_353(tokens)
                                case "366":  # End of NAMES list
                                    count_366 += 1
                                    if not self.use_auto_join:
                                        NAMESTOKENS.append(tokens)
                                        reset_timer("")
                                    elif self.use_auto_join:
                                        self.prtcl_366(tokens)
                                        if count_366 >= len(self.joined_channels) and got_topic >= len(self.joined_channels) and znc_connected:
                                            await self.send_message("AWAY")
                                            self.clear_chat_if_displayed()
                                            self.show_art_if_displayed()
                                            return
                                case "250": self.bprtcl_to_client(tokens)
                                case "266": self.bprtcl_to_client(tokens)
                                case "433": await self.handle_nickname_conflict(tokens)
                                case "436" | "437" if len(tokens.params) > 1 and not tokens.params[1].startswith(tuple(self.chantypes)):
                                    # Nick collision, or the nickname is temporarily unavailable. Pick another one.
                                    await self.handle_nickname_conflict(tokens)
                                case "372":
                                    if self.znc_connection:
                                        reset_timer("")
                                    self.prtcl_372(tokens)
                                case "375":
                                    if self.znc_connection:
                                        reset_timer("")
                                    self.prtcl_375(tokens)
                                case "376" | "422":  # End of MOTD, or no MOTD
                                    if tokens.command == "376":
                                        self.prtcl_376(tokens)
                                    motd_received = True
                                    if self.znc_connection:
                                        if got_005 and not self.sasl_enabled and not self.use_nickserv_auth:
                                            if self.use_auto_join:
                                                await self.automatic_join()
                                            znc_connected = True
                                            reset_timer("")
                                    elif self.use_nickserv_auth and not self.sasl_enabled and nickserv_sent_at is None:
                                        await self.send_message(f'PRIVMSG NickServ :IDENTIFY {self.nickserv_password}')
                                        self.show_text(f"Sent NickServ authentication.\n")
                                        nickserv_sent_at = time.time()
                                case "ERROR" | "432" | "464" | "465":
                                    # The server refused registration. Say why now instead of waiting out the timer.
                                    reasons = {"432": "Erroneous nickname", "464": "Password incorrect", "465": "You are banned from this server"}
                                    detail = " ".join(tokens.params if tokens.command == "ERROR" else tokens.params[1:]).strip()
                                    reason = reasons.get(tokens.command, "Server closed the connection")
                                    reason = f"{reason}: {detail}" if detail else reason
                                    raise ConnectionError(f"Registration failed ({tokens.command}): {reason}")
                                case "PING": await self.prtcl_PING(tokens)
                                case "PONG": self.prtcl_PONG(tokens)
                                case "900":
                                    logged_in = True
                                case "396": pass
                                case "BATCH": self.prtcl_BATCH(tokens)  # ZNC wraps its playback in batches
                                case _:
                                    if self.log_on:
                                        logging.error(f"Unhandled Token command in _await_welcome_message: {tokens.command}. Token: {tokens}")
                                    if self._is_error_numeric(tokens.command):
                                        self.prtcl_unhandled(tokens, line)
                                    self.gui.scroll_on_channel_click()
                        except OSError:
                            raise  # Lost connection. Let wait_for_welcome and the caller deal with it.
                        except Exception as e:
                            # One bad line must not stop registration and the auto-join.
                            logging.error(f"Error handling {tokens.command} in _await_welcome_message: {e}. Token: {tokens}")

                        if await try_finish():
                            return

                        if check_timeout():
                            # Timeout occurred
                            if self.znc_connection:
                                await replay_znc_sync()
                                return

                # Runs after each read, and after a quiet READ_TIMEOUT. NickServ may have gone silent.
                if await try_finish():
                    return

                if self.znc_connection and check_timeout():
                    await replay_znc_sync()
                    return

                # Check for overall timeout
                elapsed_time = asyncio.get_running_loop().time() - start_time
                if elapsed_time > MAX_WAIT_TIME:
                    if not got_001:
                        # The socket opened but the server never registered us. Fail the connect
                        # so the caller doesn't mark this client connected or start its loops.
                        raise ConnectionError(f"No welcome message (001) from {self.server} within {MAX_WAIT_TIME} seconds")
                    self.show_text("\nMaximum sync time exceeded\n")
                    if self.znc_connection:
                        await replay_znc_sync()
                    elif got_001:
                        # The server accepted us but a step never finished. Join anyway.
                        await finish()
                    return
        finally:
            self._rx_leftover = buffer

    async def send_message(self, message):
        """Write one line to the server.

            Returns:
                True once the line is written, and drained or still queued behind a slow
                connection. False if it could not be sent (no connection, or a socket error).
                Protocol callers may ignore the result.
                Callers that echo the line to the chat should use ``send_user_message``.
        """
        try:
            if self.log_on:
                logging.debug(f"Attempting to send message: {self.hide_secrets(message)}")
            if self.writer is None:
                logging.warning("send_message called, but self.writer is not set.")
                return False

            if self.log_on:
                logging.debug("Writing to writer...")
            self.writer.write(f'{message}\r\n'.encode('UTF-8'))

            if self.log_on:
                logging.debug("Draining writer...")
            await asyncio.wait_for(self.writer.drain(), timeout=10)
            return True

        except (ssl.SSLError, ConnectionResetError, ConnectionRefusedError,
                BrokenPipeError, TimeoutError, OSError) as e:
            if isinstance(e, TimeoutError) and self.writer is not None and not self.writer.is_closing():
                # The line is already in the transport's buffer and goes out when the connection catches
                # up. Calling it a failure would have the user send it again and the server get it twice.
                logging.warning(f"Draining the writer timed out; the line stays queued: {e}")
                self.show_text("The connection is slow. Your line is queued and will be sent when it catches up.\n", store=False)
                return True
            logging.error(f"{type(e).__name__} in send_message: {e}")
            self.show_text(f"Connection Error: {e}: Cannot send message.\n")

        except Exception as e:
            logging.error(f"Unexpected exception in send_message: {e}")
            self.show_text(f"Unexpected Error: {e}: Cannot send message.\n")

        return False

    async def send_user_message(self, message):
        """Send a line the user typed. On failure, tell them and flag it so the GUI keeps their text.

            Returns:
                True if the line was sent. False if not; the caller must then skip any
                chat echo, history save and log entry for the line.
        """
        self.send_limiter.configure(*self.limiter_settings())
        if not await self.send_limiter.acquire():
            return False  # Cancelled with /cancel while it waited. The line is dropped, and the text is not put back.
        if await self.send_message(message):
            return True
        self.user_send_failed = True
        if self.writer is None:
            self.show_text("Not connected. Message not sent.\n", store=False)
        return False

    def visible_text(self, target, text):
        """``text`` for the screen, or ``<hidden>`` when it goes to services or a ZNC module, where a password is typed."""
        line = f"PRIVMSG {target} :{text}"
        return text if self.hide_secrets(line) == line else "<hidden>"

    def is_valid_channel(self, channel):
        return any(channel.startswith(prefix) for prefix in self.chantypes)

    # Commands whose arguments are a password, and the nicknames of services that are sent one.
    _SECRET_COMMANDS = frozenset({'PASS', 'OPER', 'NS', 'NICKSERV', 'CS', 'CHANSERV', 'IDENTIFY'})
    _SERVICE_NICKS = frozenset({'nickserv', 'chanserv', 'authserv', 'userserv', 'saslserv', 'hostserv', 'memoserv',
                                'botserv', 'operserv', 'groupserv', 'ns', 'cs', 'q', 'x'})  # q is QuakeNet's bot and x is Undernet's. Both take AUTH or LOGIN with a password.

    @classmethod
    def hide_secrets(cls, line):
        """The line as it may be written to the debug log, with passwords and keys replaced by ``<hidden>``.

        Hidden: the AUTHENTICATE payload, PASS, OPER, a key in JOIN, the key in a MODE that sets or
        removes +k, and any PRIVMSG or NOTICE to a services bot (``NickServ :IDENTIFY secret``) or a
        ZNC module (``*controlpanel``), since those are where a password is typed.
        """
        command, _, rest = line.partition(' ')
        upper = command.upper()
        if upper == 'AUTHENTICATE':
            return line if rest in rude_sasl.PREFERENCE else 'AUTHENTICATE <hidden>'
        if upper in cls._SECRET_COMMANDS:
            return f"{command} <hidden>"
        if upper in ('PRIVMSG', 'NOTICE'):
            target, _, text = rest.partition(' ')
            bare = target.lstrip('@+%&~')
            nick = bare.split('@', 1)[0].lower()
            # Q@CServe.quakenet.org and X@channels.undernet.org: a nick@server target is a service, never a user.
            if text and (nick in cls._SERVICE_NICKS or nick.startswith('*') or '@' in bare[1:]):
                return f"{command} {target} :<hidden>"
            return line
        if upper == 'MODE':
            target, _, rest = rest.partition(' ')
            modes, _, params = rest.partition(' ')
            if params and 'k' in modes:
                return f"MODE {target} {modes} <hidden>"
            return line
        return cls.hide_channel_key(line)

    @classmethod
    def hide_received(cls, text):
        """Received data as it may be written to the debug log. The server echoes our own lines back with
        ``echo-message``, so ``:rude!u@h PRIVMSG NickServ :IDENTIFY secret`` comes in and must be masked as the
        line we sent was. ``text`` is one line or a block of lines, as text or as bytes."""
        if isinstance(text, (bytes, bytearray)):
            text = bytes(text).decode('utf-8', errors='replace')
        if 'PRIVMSG' not in text and 'NOTICE' not in text and 'JOIN' not in text:
            return text
        lines = text.split('\n')
        for number, line in enumerate(lines):
            body = line
            if body.startswith('@'):
                _, _, body = body.partition(' ')
            if body.startswith(':'):
                _, _, body = body.partition(' ')
            hidden = cls.hide_secrets(body)
            if hidden != body:
                lines[number] = line[:len(line) - len(body)] + hidden
        return '\n'.join(lines)

    @staticmethod
    def hide_channel_key(line):
        """Replace the key in a ``JOIN`` line, so it stays out of the debug log."""
        command, _, rest = line.partition(' ')
        if command.upper() != 'JOIN':
            return line
        parts = rest.split(' ')
        return f"JOIN {parts[0]} <hidden>" if len(parts) > 1 else line

    async def join_and_who(self, channel, key=None):
        """What /join does: join, then ask who is there. Callers that already hold a channel name use this
        and not ``command_parser("/join ...")``, which would split the name on any whitespace inside it."""
        if await self.join_channel(channel, key):
            await self.send_who(channel)
            if channel not in self.cap_who_for_chan:
                self.cap_who_for_chan.append(channel)
            self.gui.highlight_who_channels()
            self.gui.update_channel_label()

    @staticmethod
    def unsafe_word(text):
        """True when ``text`` has a character that would end a word or garble a line: any whitespace (the
        no-break space and the Unicode spaces too) or control character."""
        return any(c.isspace() or unicodedata.category(c) == 'Cc' for c in text)

    async def join_channel(self, channel, key=None):
        """Send JOIN for a channel. A key given here, or remembered from an earlier join, goes with it.

        Returns True when the JOIN was sent, and False when nothing was sent (not connected, a bad or
        repeated name, a limit, or a failed write), so a caller can skip what only makes sense after a join.
        """
        try:
            chantypes = tuple(self.chantypes)
            channel_count = sum(1 for c in self.joined_channels if c.startswith(chantypes))
            if not self.is_connected:
                logging.warning(f"join_channel({channel}) skipped: client is not marked as connected.")
                return False
            if not self.is_valid_channel(channel):
                self.show_text(f"Invalid channel name {channel}.\n")
                return False
            if self.unsafe_word(channel) or (key and self.unsafe_word(key)):
                self.show_text(f"Not joining {channel!r}: a channel name or key can't hold spaces or control characters.\n")
                return False

            # A limit of 0 or less means the server didn't tell us one.
            if self.channellen > 0 and len(channel) > self.channellen:
                self.show_text(f"Maximum Channel Character Limit Reached, Max Allowed: {self.channellen}\n")
                return False

            if self.chan_limit > 0 and channel_count >= self.chan_limit:
                self.show_text(f"You have reached the maximum number of channels allowed.\n")
                return False

            # #Foo and #foo are one channel.
            folded = self.casefold(channel)
            already = next((c for c in self.joined_channels if self.casefold(c) == folded), None)
            if already is not None:
                self.show_text(f"You are already in channel {already}.\n")
                return False

            key = key or self.channel_keys.get(folded)
            self.pending_join_keys.pop(folded, None)  # A key from an earlier try must not be taken for this one.
            command = f'JOIN {channel} {key}' if key else f'JOIN {channel}'
            if not await self.send_message(command):
                self.show_text(f"Could not send the join for {channel}.\n")
                return False

            # The key is kept for later joins only once the server lets us in (see confirm_join_key).
            if key:
                self.pending_join_keys[folded] = key

            # Ensure the server and channel entries exist in the dictionary
            self.channel_messages.setdefault(self.server, {}).setdefault(channel, [])

            self.joined_channels.append(channel)
            self.update_gui_channel_list()  # Update the channel list in GUI
            return True
        except Exception as e:
            logging.error(f"Error in join_channel: {e}")
            return False

    def adopt_channel_spelling(self, channel):
        """Our own JOIN arrived. Keep the channel under the spelling the server uses.

        /join #foo can come back as JOIN #Foo. The server keys its NAMES, TOPIC and MODE replies by its own
        spelling, so everything we stored under the typed one moves to it. Returns True when something moved.
        """
        folded = self.casefold(channel)
        typed = next((c for c in self.joined_channels if c != channel and self.casefold(c) == folded
                      and c.startswith(tuple(self.chantypes))), None)
        if typed is None:
            return False

        def renamed(names):
            names[:] = [channel if name == typed else name for name in names]
            seen = set()
            names[:] = [name for name in names if not (name in seen or seen.add(name))]

        renamed(self.joined_channels)
        for names in (self.detached_channels, self.cap_who_for_chan):
            renamed(names)
        history = self.channel_messages.get(self.server, {})
        for table in (history, self.channel_users, self.user_modes, self.mentions,
                      self.highlighted_channels.get(self.server_name, {}),
                      getattr(self.gui, "channel_topics", {}).get(self.server_name, {})):
            if typed in table:
                moved = table.pop(typed)
                if isinstance(moved, list) and isinstance(table.get(channel), list):
                    moved = moved + table[channel]
                table[channel] = moved
        self._mention_nick_cache.pop(typed, None)
        if self.current_channel == typed:
            self.current_channel = channel
        if hasattr(self.gui, "rename_pop_out"):
            self.gui.rename_pop_out(self.server_name, typed, channel)
        self.update_gui_channel_list()
        return True

    def confirm_join_key(self, channel):
        """Our own JOIN arrived, so the key sent with it was right. Keep it for a rejoin."""
        folded = self.casefold(channel)
        key = self.pending_join_keys.pop(folded, None)
        if key:
            self.channel_keys[folded] = key

    async def detach_channel(self, channel):
        if channel in self.joined_channels:
            self.detached_channels.append(channel)
            self.joined_channels.remove(channel)

            # Remove the channel entry from the highlighted_channels dictionary
            if self.server_name in self.highlighted_channels:
                self.highlighted_channels[self.server_name].pop(channel, None)

            self.update_gui_channel_list()
            self.show_text(f"You have \x02DETACHED\x0F from \x02{channel}\x0F\n")
            self.show_text(f"To \x02REATTACH\x0F simply issue a normal /join \x02{channel}\x0F\n")

    def restore_channel_bg_colors(self):
        # Update and restore the highlighted background color for all previously highlighted channels
        updated_highlighted_channels = {}
        for channel, highlighted_info in self.highlighted_channels.get(self.server_name, {}).items():
            if highlighted_info is not None:
                old_index = highlighted_info.get('index')
                if old_index is not None:
                    # Find the new index in the current listbox
                    new_index = None
                    try:
                        for idx in range(self.gui.channel_selector_list.count()):
                            if self.gui.channel_selector_list.item(idx).text() == channel:
                                new_index = idx
                                break
                    except Exception as e:
                        logging.error(f"Error1 in restore_channel_bg_colors: {e}")

                    if new_index is not None:
                        # Update the index in the highlighted info
                        highlighted_info['index'] = new_index

                        # Set the background color directly based on the dictionary entry
                        try:
                            bg_color = highlighted_info.get('bg', self.mention_note_color)
                            color = QColor(bg_color)  # Convert string to QColor
                            self.gui.channel_selector_list.item(new_index).setBackground(color)
                        except Exception as e:
                            logging.error(f"Error2 in restore_channel_bg_colors: {e}")

                        # Update the dictionary with the new index
                        updated_highlighted_channels[channel] = highlighted_info

        # Update the highlighted_channels dictionary with the new indexes
        self.highlighted_channels[self.server_name] = updated_highlighted_channels

    def is_displayed(self):
        """True when this client is the one whose server is selected in the GUI."""
        return self.gui.irc_client is self

    @property
    def command_channel(self):
        """The channel a slash command acts on: the pop-out's channel, else the selected one."""
        context = _pop_out_context.get()
        return context[0] if context else self.current_channel

    @staticmethod
    def is_info_tab(name):
        """True for the client's own tabs (``!HELP!``, ``!SEARCH!``, ``!WHOIS!``, ``!MENTIONS!``), which aren't places to send to."""
        return bool(name) and len(name) > 1 and name.startswith('!') and name.endswith('!')

    def sendable_channel(self, dcc_chat=False):
        """The channel or private chat a typed message or ``/me`` goes to, or None after saying why it can't.

            A DCC chat tab (``=nick``) takes typed text and ``/me`` only, which pass ``dcc_chat=True``.
            Other commands would send to ``=nick`` as if it were a nickname on the server.

            Uses ``command_channel``, so a pop-out sends to its own channel. The client's own tabs are
            refused here, so ``PRIVMSG !SEARCH! ...`` never reaches the server.
        """
        channel = self.command_channel
        if not channel:
            self.show_text("No channel selected. Use /join to join a channel.\n", store=False)
            return None
        if self.is_info_tab(channel):
            self.show_text(f"{channel} is a read-only tab. Select a channel or a private chat to send a message.\n", store=False)
            return None
        if channel.startswith("=") and not dcc_chat:
            self.show_text(f"{channel} is a DCC chat. Only typed lines and /me go there.\n", store=False)
            return None
        return channel

    def echoes_here(self, channel):
        """True when text for ``channel`` should be written by show_text right now."""
        context = _pop_out_context.get()
        return channel == self.current_channel or (context is not None and context[0] == channel)

    def pop_out_window(self, channel):
        """Return the pop-out window showing ``channel`` on this server, or None."""
        if channel not in self.gui.popped_out_channels.get(self.server_name, []):
            return None
        window_list = self.gui.pop_out_windows.get((self.server_name, channel))
        return window_list[1] if window_list else None

    def show_text(self, message, store=True):
        """Write a line to the chat view, but only when this client is the one on screen.

        A client that isn't on screen would otherwise write into another server's chat. When
        ``store`` is true its text goes to its own server buffer instead, which ``on_server_change``
        shows the next time this server is selected. Pass ``store=False`` for text that is already
        saved elsewhere (channel history, or a line this caller also adds to the server buffer).
        """
        context = _pop_out_context.get()
        if context is not None:
            context[1].insert_text(message.rstrip("\n"))
        elif self.is_displayed():
            self.gui.insert_text_widget(message)
        elif store:
            self.add_server_message(message if message.endswith("\n") else message + "\n")

    def clear_chat_if_displayed(self):
        if self.is_displayed():
            self.gui.clear_text_widget()

    def show_art_if_displayed(self):
        if self.is_displayed():
            self.gui.show_startup_art()

    def update_gui_channel_list(self):
        # The list belongs to the server on screen. A client joining in the background must not replace it.
        if self.gui.irc_client is not self:
            return

        # Clear existing items
        self.gui.channel_selector_list.clear()

        # Sort channels by the number of prefix characters at the beginning
        sorted_channels = sorted(
            (
                chan
                for chan in self.joined_channels
                if self.server_name in self.gui.popped_out_channels
                   and chan not in self.gui.popped_out_channels[self.server_name]
            ),
            key=lambda chan: len(chan) - len(chan.lstrip(''.join(self.chantypes)))
        )

        # Insert sorted channels into the listbox
        try:
            for chan in sorted_channels:
                self.gui.channel_selector_list.addItem(chan)
        except Exception as e:
            logging.error(f"Error1 in update_gui_channel_list: {e}")

        self.gui.highlight_who_channels()
        try:
            self.restore_channel_bg_colors()
        except Exception as e:
            logging.error(f"Error2 in update_gui_channel_list: {e}")

    def update_gui_user_list(self, channel):
        if not self.is_displayed():
            return
        self.gui.user_selector_list.clear()
        for user in self.channel_users.get(channel, []):
            self.gui.user_selector_list.addItem(user)

    async def stop_async_loop(self):
        loop = self.loop  # Access the loop from the client object

        if loop is None:
            logging.error(f"No existing loop found")
            return

        # Cancel everything except the quit tasks and the task running this call.
        # A /quit typed in a pop-out runs in an unnamed task, and awaiting your own cancelled task never finishes.
        current = asyncio.current_task()
        tasks = [task for task in asyncio.all_tasks(loop)
                 if not task.done() and task is not current and task.get_name() not in ["on_enter_key", "quit_client_task"]]

        # Cancel all tasks selected tasks.
        for task in tasks:
            task.cancel()

        # Gather tasks to ensure they are properly cancelled
        await asyncio.gather(*tasks, return_exceptions=True)

    async def cancel_client_tasks(self, keep=("load_ascii_art_macros",)):
        """Cancel and await only the background tasks that belong to this client.

        Never touches other clients' tasks and never cancels the task that is calling this.
        """
        current = asyncio.current_task()
        doomed = []
        for name, task in list(self.tasks.items()):
            if name in keep:
                continue
            if task is current:
                continue
            if not task.done():
                task.cancel()
                doomed.append(task)
            self.tasks.pop(name, None)

        if doomed:
            await asyncio.gather(*doomed, return_exceptions=True)

    async def close_connection(self):
        """Close this client's own socket (and only this client's) and drop the references."""
        writer, self.writer = self.writer, None
        self.reader = None
        if writer is None:
            return
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=5)
        except ssl.SSLError as e:
            logging.info(f"closed (server sent data after close_notify): {e}")
            pass
        except Exception as e:
            logging.debug(f"Error closing connection for {self.server_name}: {e}")

    async def shutdown_connection(self):
        """Stop this client's loops and close its socket. Safe to call more than once."""
        self.loop_running = False
        if self.dcc is not None:
            self.dcc.shutdown()
        await self.cancel_client_tasks()
        await self.close_connection()

    def reset_state(self):
        self.motd_dict.clear()
        self.joined_channels.clear()
        self.motd_lines.clear()
        self.channel_users.clear()
        self.user_modes.clear()
        self.names_pending.clear()
        self.pending_join_keys.clear()
        self.mode_to_symbol.clear()
        self.whois_data.clear()
        if self.is_displayed():
            self.gui.download_channel_list.clear()  # The /list results belong to the server on screen
        self.whois_executed.clear()

        # Start the WHO and WHOIS passes over for the next connection. Keep the entries that are not
        # channels (direct messages and the !HELP! style tabs), which are listed to be skipped.
        chantypes = tuple(self.chantypes)
        self.cap_who_for_chan[:] = [name for name in self.cap_who_for_chan if not name.startswith(chantypes)]
        self.who_for_chan_complete = False
        self.whois_gathering_complete = False
        self.who_user_data.clear()
        self.user_hostmasks.clear()
        self.account_cache.clear()
        self.away_users_dict.clear()
        self.current_channel = ''

    def start_who_task(self, replace=False):
        """Make sure one WHO task is running for this client.

        A running task is left alone unless ``replace`` is true. Replacing is safe: that task
        has no cleanup that touches shared state when it is cancelled.
        """
        task = self.tasks.get("auto_who")
        if task is not None and not task.done():
            if not replace:
                return
            task.cancel()
        self.tasks["auto_who"] = spawn(self.request_who_for_all_channels(), name="auto_who_task", loop=self.loop)

    def restart_who_tasks(self):
        """Start the WHO and WHOIS tasks again after a reconnect.

        The WHO task is always replaced, so it starts from the cleared state. The WHOIS worker
        ends once it has run, so it is only started again when it has finished. A running one
        is left alone, because cancelling it would switch off ``loop_running``.
        """
        self.start_who_task(replace=True)
        task = self.tasks.get("el_worker")
        if task is None or task.done():
            self.tasks["el_worker"] = spawn(self.the_worker(), name="la_worker", loop=self.loop)

    def grab_server_name(self, config_file):
        if sys.platform.startswith('win'):
            split_config = config_file.split("\\")
            server = split_config[-1].split(".")
            return server[0]
        else:
            split_config = config_file.split("/")
            server = split_config[-1].split(".")
            return server[0]

    def replace_dms_in_gui(self):
        """Put this client's saved private chats back in its channel list, ahead of its channels.

        A chat is added only when this client's own ``joined_channels`` lacks it. The list on
        screen belongs to whichever server is displayed, so it says nothing about this client:
        another server's open ``NickServ`` chat must not hide this one's, and after a reconnect
        the screen still shows chats that ``reset_state`` has just emptied from the client.
        """
        have = {self.casefold(name) for name in self.joined_channels}
        missing = []
        for dm in self.dm_list:
            folded = self.casefold(dm)
            if folded not in have:
                have.add(folded)
                missing.append(dm)

        self.joined_channels = missing + self.joined_channels
        self.update_gui_channel_list()

    async def reconnect(self, config_file):
        """Try to reconnect after a lost connection, then give up.

        Waits a growing delay between attempts (15 s, 30 s, 60 s... or 5 s, 10 s... for ZNC,
        capped at 5 minutes). If every attempt fails it stops this client's loops and tells the
        user to run /connect, instead of retrying forever. /disconnect and /connect can
        interrupt it at any time, because ``reconnecting`` is true while it runs.
        """
        disconnected_server = self.grab_server_name(config_file)
        MAX_RETRIES = 5
        MAX_DELAY = 300
        delay = 15 if not self.znc_connection else 5
        if self.disconnect_requested:
            return

        self.reconnecting = True
        try:
            self.add_server_message(f"****Resetting State\n")
            self.is_connected = False
            self.reset_state()
            notice = f"You have been \x0304DISCONNECTED\x0F Auto Reconnecting In Progress\x0303... in {delay} seconds\x0F \n"
            if self.gui.irc_client is self:
                self.show_text(notice, store=False)
            self.add_server_message(notice)

            for attempt in range(1, MAX_RETRIES + 1):
                try:
                    self.add_server_message(f"****Server {disconnected_server} Disconnected\n")
                    self.add_server_message(f"****Attempt {attempt} of {MAX_RETRIES} in {delay} seconds\n")
                    await asyncio.sleep(delay)

                    await self.connect(config_file)
                    self.replace_dms_in_gui()
                    self.is_connected = True
                    self.loop_running = True
                    self.restart_who_tasks()
                    self.add_server_message(f"****Connected: {self.loop_running}\n")
                    return True

                except Exception as e:
                    logging.error(f"Failed to reconnect ({attempt}/{MAX_RETRIES}): {e}")
                    delay = min(delay * 2, MAX_DELAY)

            # Every attempt failed. Stop this client's loops and leave the retry to the user.
            logging.error(f"Giving up reconnecting to {disconnected_server} after {MAX_RETRIES} attempts.")
            message = f"Could not reconnect to {disconnected_server} after {MAX_RETRIES} attempts. Type /connect {disconnected_server} to try again.\n"
            self.add_server_message(message)
            if self.gui.irc_client is self:
                self.show_text(message, store=False)
            self.is_connected = False
            await self.shutdown_connection()
            return False
        finally:
            self.reconnecting = False

    async def away_watcher(self):
        while self.loop_running:
            try:
                if not self.use_auto_away:
                    await asyncio.sleep(250)
                    self.save_away_users_to_file()
                    continue

                await asyncio.sleep(120)
                date_time_now = datetime.now().strftime('[%Y-%m-%d %H:%M:%S]')
                user_away = self.watcher.check_auto_away()

                if user_away and self.nickname not in self.away_users_dict:
                    self.away_users_dict[self.nickname] = f"Auto Away @ {date_time_now}"

                    self.gui.highlight_away_users()
                    await self.send_message(f"AWAY :Auto Away @ {date_time_now}")
                    self.gui.update_users_label()
                    self.save_away_users_to_file()
                else:
                    self.save_away_users_to_file()

            except Exception as e:
                logging.exception(f"Exception occurred during auto away: {e}")

    async def keep_alive(self, config_file):
        while self.loop_running:
            try:
                # Break loop if self.loop_running is False.
                if not self.loop_running:
                    break

                await asyncio.sleep(60)
                self.ping_start_time = time.time()
                await self.send_message(f'PING {self.server}')

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting keep_alive loop.")
                raise

            except (ConnectionResetError, OSError) as e:
                logging.error(f"Connection Exception caught in keep_alive: {e}")
                if not self.loop_running:
                    logging.error("loop not running. breaking keep_alive")
                    break
                else:
                    continue

            except AttributeError as e:
                logging.error(f"AttributeError caught in keep_alive: {e}")
                continue

            except Exception as e:
                logging.error(f"Unhandled exception in keep_alive: {e}")
                continue

    async def thread_killer(self):
        while self.loop_running:
            try:
                await asyncio.sleep(90)
                self.wait_for_threads()
            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting thread_killer loop.")
                raise
            except Exception as e:
                logging.error(f"Error in thread_killer: {e}")

    async def auto_save(self):
        while self.loop_running:
            try:
                await asyncio.sleep(30)
                await self.save_channel_messages()
                if not self.loop_running:
                    break

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting auto_save loop.")
                raise

            except AttributeError as e:  # Catch AttributeError
                logging.error(f"AttributeError caught in auto_save: {e}")
                continue

            except Exception as e:  # Catch other exceptions
                logging.error(f"Unhandled exception in auto_save: {e}")
                continue

    async def auto_trim(self):
        while self.loop_running:
            try:
                await asyncio.sleep(125)
                self.trim_messages()
                if not self.loop_running:
                    break

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting auto_trim loop.")
                raise

            except AttributeError as e:  # Catch AttributeError
                logging.error(f"AttributeError caught in auto_trim: {e}")
                continue

            except Exception as e:  # Catch other exceptions
                logging.error(f"Unhandled exception in auto_trim: {e}")
                continue

    async def the_cleaner(self):
        while self.loop_running:
            try:
                await asyncio.sleep(1200)
                self.away_notified.clear()
            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting the_cleaner loop.")
                raise
            except Exception as e:
                logging.error(f"Cleaner Error: {e}")

    async def away_updater(self):
        while self.loop_running:
            try:
                if self.whois_gathering_complete:
                    self.update_away_status()
                    await asyncio.sleep(300)
                else:
                    await asyncio.sleep(60)

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting away_updater loop.")
                raise
            except Exception as e:
                logging.error(f"away_updater Error: {e}")

    async def the_worker(self):
        while self.loop_running:
            try:
                if self.who_for_chan_complete:
                    await self.whois_worker()
                    self.whois_data.clear()
                    self.whois_gathering_complete = True
                    break
                else:
                    await asyncio.sleep(60)

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting the_worker loop.")
                raise
            except Exception as e:
                logging.error(f"the_worker Error: {e}")

    async def request_who_for_all_channels(self):
        """Send WHO for every joined channel that has not had one, and keep watching for more.

        Only channels get a WHO. Direct messages and the info tabs are other users or local tabs,
        so they are only marked as done, with no request and no pause.

        Each round looks at ``joined_channels`` again, so a channel that joins later, or a list
        that was replaced or changed during the pause, is still covered. The 14 second pause after
        each WHO stays, because some servers rate limit WHO. ``who_for_chan_complete`` is set
        whenever every joined channel has had its WHO. The task ends when ``loop_running`` is
        false or it is cancelled, and a failure in one round is logged and does not end it.
        """
        WHO_PAUSE = 14  # seconds between WHO requests
        IDLE_POLL = 5   # seconds between looks for new channels

        await asyncio.sleep(4)
        while self.loop_running:
            try:
                channel = None
                has_channels = False
                if self.is_connected:
                    chantypes = tuple(self.chantypes)
                    marked = False
                    for name in list(self.joined_channels):
                        if name.startswith(chantypes):
                            has_channels = True
                            if channel is None and name not in self.cap_who_for_chan:
                                channel = name
                        elif name not in self.cap_who_for_chan:
                            self.cap_who_for_chan.append(name)  # A DM or info tab: nothing to WHO
                            marked = True
                    if marked:
                        self.gui.highlight_who_channels()

                if channel is None:
                    if has_channels:
                        self.who_for_chan_complete = True
                    await asyncio.sleep(IDLE_POLL)
                    continue

                await self.send_who(channel)
                self.gui.highlight_away_users()
                self.cap_who_for_chan.append(channel)
                await asyncio.sleep(WHO_PAUSE)
                self.gui.highlight_who_channels()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"Error in request_who_for_all_channels: {e}")
                await asyncio.sleep(IDLE_POLL)

    async def request_who_for_missing_users(self):
        modes_to_strip = ''.join(self.mode_values)
        while self.loop_running:
            try:
                await asyncio.sleep(600)
                for channel in self.joined_channels:
                    users = self.channel_users.get(channel, [])
                    if users:
                        for user in users:
                            cleaned_user = user.lstrip(modes_to_strip)
                            if cleaned_user not in self.who_user_data:
                                await asyncio.sleep(10)
                                await self.send_who(cleaned_user)
            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting request_who_for_missing_users loop.")
                raise
            except Exception as e:
                logging.error(f"Error in request_who_for_missing_users: {e}")

    def handle_server_message(self, line):
        data = line + "\n"
        self.add_server_message(data)

    def add_notice_to_history(self, target, message):
        """Save a channel NOTICE in that channel's history only. A channel we aren't in gets no new history."""
        history = self.channel_messages.get(self.server, {})
        if target in history:
            history[target].append(message)

    # At most this many CTCP replies per sender, and in all, in any CTCP_WINDOW seconds.
    CTCP_PER_SENDER = 3
    CTCP_IN_ALL = 10
    CTCP_WINDOW = 10.0
    # The server tab keeps about this many characters. The oldest text is dropped first.
    SERVER_TAB_LIMIT = 200_000

    def ctcp_reply_allowed(self, sender, now=None):
        """Count a reply to ``sender`` and say whether it may be sent.

        A flood of CTCP requests would otherwise have the client answer each one until the server
        drops it for sending too much. Past the limit the request is ignored, and the first one
        ignored in each window is noted in the server tab.
        """
        now = time.monotonic() if now is None else now
        cutoff = now - self.CTCP_WINDOW
        self.ctcp_reply_times = [t for t in self.ctcp_reply_times if t > cutoff]
        key = self.casefold(sender)
        recent = [t for t in self.ctcp_replies.get(key, []) if t > cutoff]
        # Senders with nothing recent are dropped, so the table can't grow with every nick seen.
        self.ctcp_replies = {k: v for k, v in self.ctcp_replies.items() if k == key or any(t > cutoff for t in v)}
        if len(recent) >= self.CTCP_PER_SENDER or len(self.ctcp_reply_times) >= self.CTCP_IN_ALL:
            if len(recent) == self.CTCP_PER_SENDER:
                recent.append(now)  # One note per window, not one per ignored request.
                self.ctcp_replies[key] = recent
                self.add_server_message(f"CTCP: too many requests from {sender}, ignoring them for a while.\n")
            elif len(recent) < self.CTCP_PER_SENDER and len(self.ctcp_reply_times) == self.CTCP_IN_ALL:
                self.ctcp_reply_times.append(now)
                self.add_server_message("CTCP: too many requests, ignoring them for a while.\n")
            return False
        recent.append(now)
        self.ctcp_replies[key] = recent
        self.ctcp_reply_times.append(now)
        return True

    async def handle_ctcp(self, tokens):
        try:
            when = self.message_time(tokens)
            timestamp = when.strftime('[%H:%M:%S] ')
            sender = tokens.hostmask.nickname
            target = tokens.params[0]
            message = tokens.params[1]
            smessage = message.strip() # Strip any whitespaces - swee

            # A DCC offer is for the user to answer, not an automatic reply, so it doesn't depend on send_ctcp_response.
            if (tokens.command == "PRIVMSG" and smessage.startswith('\x01') and smessage.endswith('\x01')
                    and smessage[1:4].upper() == "DCC" and smessage[4:5] in (" ", "\x01")
                    and self.is_direct_message(target)):
                try:
                    age = (datetime.now().astimezone() - when.astimezone()).total_seconds()
                except TypeError:
                    age = 0
                if age > 600:
                    return  # An offer a bouncer replays from long ago can't be answered
                await self.dcc_offer(sender, smessage[5:-1])
                return

            # Detect if this is a CTCP message
            if self.send_ctcp_response:
                if smessage.startswith('\x01') and smessage.endswith('\x01'):
                    ctcp_command = smessage[1:-1].split(' ', 1)[0]  # Extract the CTCP command
                    ctcp_content = smessage[1:-1].split(' ', 1)[1] if ' ' in smessage else None  # Extract the content if present

                    if (tokens.command == "PRIVMSG"
                            and ctcp_command.upper() in ("VERSION", "MOO", "PING", "FINGER", "CLIENTINFO", "TIME")
                            and not self.ctcp_reply_allowed(sender)):
                        return

                    match ctcp_command:
                        case "VERSION" | "version":
                            if tokens.command == "PRIVMSG":
                                await self.send_message(f'NOTICE {sender} :\x01VERSION RudeChat4.2.0\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "MOO" | "moo":
                            if tokens.command == "PRIVMSG":
                                await self.send_message(f'NOTICE {sender} :\x01MoooOOO! Hi Cow!! RudeChat4.2.0\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "PING" | "ping":
                            if tokens.command == "PRIVMSG":
                                # A PING reply returns the asker's argument unchanged, so they can time the trip.
                                reply = f'PING {ctcp_content}' if ctcp_content else 'PING'
                                await self.send_message(f'NOTICE {sender} :\x01{reply}\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "FINGER" | "finger":
                            if tokens.command == "PRIVMSG":
                                await self.send_message(f'NOTICE {sender} :\x01FINGER: {self.nickname} {self.server_name} RudeChat4.2.0\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "CLIENTINFO" | "clientinfo":
                            if tokens.command == "PRIVMSG":
                                await self.send_message(f'NOTICE {sender} :\x01CLIENTINFO VERSION TIME PING FINGER\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "TIME" | "time":
                            if tokens.command == "PRIVMSG":
                                tz = pytz.timezone(str(self.time_zone))
                                local_time = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")
                                time_reply = "\x01TIME " + local_time + "\x01"
                                await self.send_message(f'NOTICE {sender} :{time_reply}')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "ACTION":
                            await self.handle_action_ctcp(timestamp, sender, target, ctcp_content, when=when)
                        case _:
                            if self.log_on:
                                logging.info(f"Unhandled CTCP command: {ctcp_command}")
                            pass
            else:
                if smessage.startswith('\x01') and smessage.endswith('\x01'):
                    ctcp_command = smessage[1:-1].split(' ', 1)[0]
                    ctcp_content = smessage[1:-1].split(' ', 1)[1] if ' ' in smessage else None

                    match ctcp_command:
                        case "ACTION":
                            await self.handle_action_ctcp(timestamp, sender, target, ctcp_content, when=when)
                        case _:
                            pass
                return
        except Exception as e:
            logging.error(f"Error in handle_ctcp: {e}")

    def add_to_server_tab(self, data):
        """Add text to this server's tab, keeping only the newest SERVER_TAB_LIMIT characters."""
        text = self.motd_dict.get(self.server_name, "") + data
        if len(text) > self.SERVER_TAB_LIMIT:
            text = text[-self.SERVER_TAB_LIMIT:]
            text = text[text.find("\n") + 1:]  # Don't start part-way through a line.
        self.motd_dict[self.server_name] = text

    def add_server_message(self, data):
        self.add_to_server_tab(data)
        self.highlight_server(server_activity=True)

    async def handle_action_ctcp(self, timestamp, sender, target, ctcp_content, when=None):
        """Show and store a ``/me`` line, in the channel it was sent to or in the private chat with the sender."""
        # Same routing as a normal message: drop a status prefix such as the @ in @#channel, and
        # file a message sent to you under the sender's name, since that is the tab for the chat.
        target = rude_ircutil.strip_statusmsg(target, self.statusmsg, self.chantypes)
        if self.is_direct_message(target):
            sender = self.dm_name(sender)
            await self.ensure_dm_tab(sender)
            target = sender

        colored_sender = self.ansi_color_nickname(sender)
        colored_content = self.color_message_mentions(target, ctcp_content)
        try:
            if self.use_time_stamp:
                action_message = f"{timestamp}* {colored_sender} {colored_content}\n"
            else:
                action_message = f"* {colored_sender} {colored_content}\n"

            # Update the message history
            if self.server not in self.channel_messages:
                self.channel_messages[self.server] = {}
            if target not in self.channel_messages[self.server]:
                self.channel_messages[self.server][target] = []

            self.channel_messages[self.server][target].append(action_message)
            self.log_message(self.server_name, target, sender, ctcp_content, is_sent=False, is_action=True, when=when)

            # Display the message in the text_widget if the target matches the current channel or DM
            if (
                target == self.current_channel
                and self.gui.irc_client == self
                and (
                    self.server_name not in self.gui.popped_out_channels
                    or target not in self.gui.popped_out_channels[self.server_name]
                )
            ):
                self.show_text(action_message, store=False)

            elif (
                self.server_name in self.gui.popped_out_channels
                and target in self.gui.popped_out_channels[self.server_name]
            ):
                try:
                    window_list = self.gui.pop_out_windows.get((self.server_name, target))
                    window = window_list[1] if window_list else None
                    if window != None:
                        window.insert_text(action_message.strip("\n"))
                except Exception as e:
                    logging.error(f"Error Handling Popped Out Windows ACTION command: {e}")

            else:
                # If it's not the currently viewed channel, highlight the channel in green in the Listbox
                if target != self.current_channel:
                    for idx in range(self.gui.channel_selector_list.count()):
                        if self.gui.channel_selector_list.item(idx).text() == target:
                            current_bg = self.gui.channel_selector_list.item(idx).background().color().name()

                            if current_bg != "#ff0000":
                                self.gui.channel_selector_list.item(idx).setBackground(QColor(self.activity_note_color))
                            break
        except Exception as e:
            logging.error(f"Exception in handle_action_ctcp: {e}")

    def trim_messages(self):
        for server, channels in self.channel_messages.items():
            # Trim the message history for remaining channels to the last 800 messages
            for channel, messages in channels.items():
                channels[channel] = messages[-800:]

    def remove_bang_channels(self):
        try:
            for server, channels in self.channel_messages.items():
                # Identify keys to be deleted
                keys_to_delete = [channel for channel in channels.keys() if channel.startswith('!') and channel.endswith('!')]

                # Delete identified keys
                for key in keys_to_delete:
                    del channels[key]
        except Exception as e:
            logging.error(f'Error in remove_bang_channels: {e}')

    def remove_help_info(self):
        try:
            for server, channels in self.channel_messages.items():
                if "!HELP!" in channels:
                    del channels["!HELP!"]
        except Exception as e:
            logging.error(f'Error in remove_help_info: {e}')

    async def notify_user_of_mention(self, server, channel, sender, message):
        notification_msg = f"<{sender}> {message}"

        # Highlight the mentioned channel in the channel_selector_list if it's not selected
        if (channel != self.current_channel) or (sender != self.current_channel):
            self.highlight_channel(channel)

        # Highlight the server in the server_selector_list if it's not selected
        self.highlight_server(is_mention=True)

        # Play the beep sound/notification
        if self.use_beep_noise == True:
            await self.trigger_beep_notification(sender=sender, channel_name=channel, message_content=notification_msg)

    def highlight_channel(self, channel):
        try:
            # Ensure the channel is part of the joined_channels before highlighting
            if channel in self.joined_channels and self.gui.irc_client == self:
                if channel != self.current_channel:
                    # Find and highlight the channel in the GUI listbox
                    for idx in range(self.gui.channel_selector_list.count()):
                        if self.gui.channel_selector_list.item(idx).text() == channel:
                            self.gui.channel_selector_list.item(idx).setBackground(QColor(self.mention_note_color))
                            self.gui.channel_selector_list.scrollToItem(self.gui.channel_selector_list.item(idx))
                            break
        except Exception as e:
            logging.error(f"Exception in highlight_channel: {e}")

    def highlight_server(self, server_activity=False, is_mention=False):
        idx = -1 # Initialize index to -1 (not found)

        # 1. Iterate through the QComboBox items to find the correct server index
        for i in range(self.gui.server_selector_box.count()):
            item_text = self.gui.server_selector_box.itemText(i)
            # An entry is the name, or "name - 23ms" once it has a ping. A name can hold a hyphen but not a space.
            clean_item_name = item_text.split(' ', 1)[0]
            
            # Check if the cleaned item name matches the current server's name
            if clean_item_name == self.server_name:
                idx = i
                break
            
        if idx != -1:
            bg_color_str = None
            
            if server_activity:
                bg_color_str = self.activity_note_color

            if is_mention and self.gui.irc_client != self:
                bg_color_str = self.mention_note_color

            # Apply the Highlight if a color was determined
            if bg_color_str:
                fg_color_str = self.gui.list_server_fg
                
                # Convert color strings to QColor objects
                bg_color = QColor(bg_color_str)
                fg_color = QColor(fg_color_str)
                
                # Apply Background Color to the item
                self.gui.server_selector_box.setItemData(
                    idx,
                    bg_color,
                    Qt.ItemDataRole.BackgroundRole
                )
                
                # Apply Foreground Color to the item
                self.gui.server_selector_box.setItemData(
                    idx,
                    fg_color,
                    Qt.ItemDataRole.ForegroundRole
                )

                # Store the colors in the gui's tracking dictionary
                self.gui.server_colors[idx] = {'fg': fg_color_str, 'bg': bg_color_str}

        return

    async def trigger_beep_notification(self, sender=None, channel_name=None, message_content=None):
        """
        You've been pinged! Plays a beep or noise on mention.
        """
        try:
            thread = None
            if sys.platform.startswith("linux"):
                thread = threading.Thread(target=self.linux_trigger_sound)

            elif sys.platform == "darwin":
                # macOS-specific notification sound using afplay
                thread = threading.Thread(target=self.mac_trigger_sound)

            elif sys.platform == "win32":
                # Windows-specific notification using winsound
                thread = threading.Thread(target=self.win_trigger_sound)

            if thread:
                thread.start()
                self.ping_threads.append(thread)

            # Trigger desktop notification
            self.gui.trigger_desktop_notification(sender, channel_name, message_content)
        except Exception as e:
            logging.error(f"Error triggering desktop notification: {e}")

    def wait_for_threads(self):
        """Wait for all threads to finish."""
        if self.ping_threads:
            for thread in list(self.ping_threads):
                # Check if the thread is already stopped
                if "stopped" in str(thread):
                    thread.join()
                    self.ping_threads.remove(thread)
                else:
                    return
        else:
            return

    def mac_trigger_sound(self):
        if self.custom_sounds:
            if shutil.which("afplay"):
                sound_path = os.path.join(G_SOURCE_DIR, "Resources", "Sounds", "Notification4.wav")
                # Argument list, no shell, so spaces in the install path are safe.
                subprocess.run(["afplay", sound_path], check=False)
        else:
            subprocess.run(["afplay", "/System/Library/Sounds/Ping.aiff"], check=False)

    def linux_trigger_sound(self):
        if self.custom_sounds:
            if shutil.which("paplay"):
                sound_path = os.path.join(G_SOURCE_DIR, "Resources", "Sounds", "Notification4.wav")
                # Argument list, no shell, so spaces in the install path are safe.
                subprocess.run(["paplay", sound_path], check=False)
        else:
            os.system("echo -e '\a'")

    def win_trigger_sound(self):
        try:
            import winsound
            duration = 75  # milliseconds
            frequency = 1200  # Hz
            winsound.Beep(frequency, duration)
        except Exception as e:
            logging.error(f"Error triggering Windows beep sound: {e}")

    def green_texter(self, message):
        arrow_symbols = ['>', '»', '→', '⇒', '↣', '➜', '➤', '➡', '➝', '➞', '➟', '➠', '->', '=>']
        if self.green_text:
            if any(message.startswith(symbol) for symbol in arrow_symbols):
                return f'\x0303{message}\x0F'
            else:
                return message
        else:
            return message

    def replace_emojis(self, message):
        """The text of a line we send or show as ours, with smileys and ``:alias:`` names turned into emoji.

            Nothing changes when ``use_emojis`` or ``emoji_outgoing`` is off. ``emoji_smileys`` turns off just the
            text smileys. The rules are in ``Util/emoji_filter.py``.
        """
        if not self.use_emojis or not self.emoji_outgoing:
            return message
        return emoji_filter.convert(message, smileys=self.emoji_smileys)

    def replace_incoming_emojis(self, message):
        """The same for a line someone else sent. Off unless ``emoji_incoming`` is on, so other people's text
        is shown as they typed it."""
        if not self.use_emojis or not self.emoji_incoming:
            return message
        return emoji_filter.convert(message, smileys=self.emoji_smileys)

    def is_ignored(self, tokens):
        """True when the line comes from someone on the ignore list. A line from a server has no hostmask and never is."""
        return bool(tokens.hostmask) and self.should_ignore_sender(str(tokens.hostmask))

    def should_ignore_sender(self, sender_hostmask):
        for ignored in self.ignore_list:
            if rude_ircutil.mask_matches(ignored, sender_hostmask, self.casemapping):
                return True
        return False

    async def notify_user_if_mentioned(self, message, target, sender, timestamp):
        # Same test the highlighting uses, so a channel never lights up without a /mentions entry.
        if not self.is_it_a_mention(message):
            return

        self.mentions.setdefault(target, []).append(f'{timestamp} <{sender}> {message}')

        # Reattach before notifying. The highlight only applies to channels in joined_channels.
        if self.znc_connection and target.startswith(tuple(self.chantypes)):
            target_lower = target.lower()
            is_detached = any(c.lower() == target_lower for c in self.detached_channels)
            is_joined = any(c.lower() == target_lower for c in self.joined_channels)
            if is_detached or not is_joined:
                await self.auto_attach(target)

        await self.notify_user_of_mention(self.server, target, sender, message)

    async def auto_attach(self, channel):
        channel_lower = channel.lower()
        was_detached = [c for c in self.detached_channels if c.lower() == channel_lower]
        try:
            # Remove from detached_channels (case-insensitive, safe if absent)
            self.detached_channels = [c for c in self.detached_channels if c.lower() != channel_lower]

            await self.join_channel(channel)

            # join_channel returns quietly when it refuses to join, so check that it worked.
            joined = next((c for c in self.joined_channels if c.lower() == channel_lower), None)
            if joined is None:
                self.detached_channels.extend(was_detached)
                logging.error(f"auto_attach: join_channel did not join {channel}.")
                self.show_text(f"Could not reattach to {channel}.\n")
                return

            # Save the highlight, then redraw the list so it shows. join_channel redraws before the highlight exists.
            self.save_highlight(joined, self.joined_channels.index(joined), is_mention=True)
            if self.gui.irc_client == self:
                self.update_gui_channel_list()

            await self.send_message(f"NAMES {channel}")
            await self.send_message(f"TOPIC {channel}")
        except Exception as e:
            self.detached_channels.extend(c for c in was_detached if c not in self.detached_channels and c.lower() not in [j.lower() for j in self.joined_channels])
            logging.error(f"Exception in auto_attach: {e}")

    def is_ctcp_command(self, message):
        message = message.strip()

        # Check if the message starts and ends with \x01
        if message.startswith('\x01') and message.endswith('\x01'):
            inner_message = message[1:-1].rstrip()  # Strip spaces inside the CTCP markers
            cleaned_message = f'\x01{inner_message}\x01'
            return True

        return False

    def is_direct_message(self, target):
        return self.casefold(target) == self.casefold(self.nickname)

    async def get_away_user_whois(self, target):
        if target not in self.whois_executed:
            await self.send_message(f'WHOIS {target}')
            self.whois_executed.add(target)
        return

    async def get_direct_message_target(self, sender, target):
        if self.auto_whois == True:
            if sender not in self.whois_executed:
                self.whois_user_request = True
                await self.send_message(f'WHOIS {sender}')
                self.whois_executed.add(sender)
            return target
        else:
            return target

    async def handle_znc_status_message(self, target, sender, message, mode_symbol, timestamp):
        if self.log_on:
            logging.info(f"handle_znc_status_message variables: Target: {target} / Sender: {sender} / Message: {message} / Mode symbol: {mode_symbol}")
        try:
            smessage = message.lower()

            if "disconnected" in smessage:
                self.away_notify = False
                self.extended_join = False
                self.account_notify = False

            elif sender != self.current_channel and self.server_name in self.gui.popped_out_channels and sender not in self.gui.popped_out_channels[self.server_name]:
                self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                user_mention = self.is_it_a_mention(message)
                if not user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
                elif user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)

            else:
                self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                if self.server_name in self.gui.popped_out_channels and sender not in self.gui.popped_out_channels[self.server_name]:
                    self.display_message(timestamp, sender, message, target, mode_symbol, is_direct=True)
                else:
                    await self.pip_to_pop_out(timestamp, sender, message, target, mode_symbol)

        except Exception as e:
            logging.error(f"Error in handle_znc_status_message: {e}")

    async def ensure_dm_tab(self, sender):
        """Make sure a private conversation with ``sender`` has its history, channel list entry and saved DM."""
        self.channel_messages.setdefault(self.server, {}).setdefault(sender, [])

        if sender not in self.cap_who_for_chan:
            self.cap_who_for_chan.append(sender)

        if sender not in self.joined_channels:
            self.joined_channels.append(sender)
            self.update_gui_channel_list()
            if sender not in self.dm_list:
                self.dm_list.append(sender)
                await self.save_dm_list()

    async def prepare_direct_message(self, sender, target, message, timestamp, mode_symbol, znc_privmsg, when=None):
        self.log_message(self.server_name, target, sender, message, is_sent=False, when=when)
        try:
            if sender != self.nickname:
                await self.ensure_dm_tab(sender)

                if sender.startswith("*status"):
                    self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                    await self.handle_znc_status_message(target, sender, message, mode_symbol, timestamp)
                    return

                if znc_privmsg:
                    self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                    user_mention = self.is_it_a_mention(message)
                    if not user_mention:
                        self.highlight_channel_if_not_current(target, sender, user_mention)
                    elif user_mention:
                        self.highlight_channel_if_not_current(target, sender, user_mention)

                elif sender != self.current_channel and self.server_name in self.gui.popped_out_channels and sender not in self.gui.popped_out_channels[self.server_name]:
                    self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                    user_mention = self.is_it_a_mention(message)
                    if not user_mention:
                        self.highlight_channel_if_not_current(target, sender, user_mention)
                    elif user_mention:
                        self.highlight_channel_if_not_current(target, sender, user_mention)

                else:
                    self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)

                    if self.server_name in self.gui.popped_out_channels and sender not in self.gui.popped_out_channels[self.server_name]:
                        self.display_message(timestamp, sender, message, target, mode_symbol, is_direct=True)
                    else:
                        await self.pip_to_pop_out(timestamp, sender, message, target, mode_symbol)

        except Exception as e:
            logging.error(f"Exception in prepare_direct_message: {e}")

    async def pip_to_pop_out(self, timestamp, sender, message, target, mode_symbol):
        try:
            # Get the second window from the list for the target or sender channel
            windows_list = self.gui.pop_out_windows.get((self.server_name, target)) or self.gui.pop_out_windows.get((self.server_name, sender))
            colored_nickname = self.ansi_color_nickname(sender)
            gmessage = self.color_message_mentions(target, message)

            if windows_list and len(windows_list) > 1:
                # Access the second window in the list
                window = windows_list[1]

                # Format the message
                formatted_message = f"{timestamp}<{mode_symbol}{colored_nickname}> {gmessage}" if self.use_time_stamp else f"<{mode_symbol}{colored_nickname}> {gmessage}"

                # Insert the formatted message into the second window
                window.insert_text(formatted_message)
            else:
                logging.warning(f"Window list for target {target} or sender {sender} is empty or has less than two items.")
        except Exception as e:
            logging.error(f"Error in pip_to_pop_out: {e}")

    async def show_own_message(self, target, text, when=None, action=False):
        """Show, store and log a line we sent, as the server echoed it back (``echo-message``).

        This is the one place that draws our own lines when the server echoes them. It does not highlight
        the tab or count the line as a mention, since we wrote it.
        """
        when = when or datetime.now()
        timestamp = when.strftime('[%H:%M:%S] ') if self.use_time_stamp else ""
        if not self.is_channel(target):
            target = self.dm_name(target)
            if not self.is_info_tab(target):
                await self.ensure_dm_tab(target)
        colored_sender = self.ansi_color_nickname(self.nickname)
        colored_text = self.color_message_mentions(target, text)
        if action:
            line = f"{timestamp}* {colored_sender} {colored_text}"
        else:
            user_mode = self.get_user_mode(self.nickname, target)
            mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''
            line = f"{timestamp}<{mode_symbol}{colored_sender}> {colored_text}"

        self.history_for(target).append(line + "\n")
        self.log_message(self.server_name, target, self.nickname, text, is_sent=True, is_action=action, when=when)

        window = self.pop_out_window(target)
        if window is not None:
            window.insert_text(line)
        elif target == self.current_channel and self.is_displayed():
            self.show_text(line + "\n", store=False)
        if not self.is_channel(target):
            await self._away_user_helper(target)

    async def handle_echoed_privmsg(self, tokens, when):
        """Our own PRIVMSG, sent back by the server. Nothing the server echoes is treated as incoming."""
        target = rude_ircutil.strip_statusmsg(tokens.params[0], self.statusmsg, self.chantypes)
        message = tokens.params[1]
        self.note_msgid(target, tokens)

        # A line to services or a ZNC module may hold a password. It is never drawn, as with the debug log.
        if self.hide_secrets(f"PRIVMSG {tokens.params[0]} :{message}") != f"PRIVMSG {tokens.params[0]} :{message}":
            return

        action = False
        if message.startswith("\x01"):
            if message[1:7].upper() != "ACTION":
                return  # A CTCP request we sent, such as /ctcp bob VERSION. Its reply is shown when it comes.
            message = message[7:].rstrip("\x01").lstrip(" ")
            action = True
        else:
            message = self.green_texter(self.replace_emojis(message))
        await self.show_own_message(target, message, when=when, action=action)

    async def handle_channel_message(self, sender, target, message, timestamp, mode_symbol, znc_privmsg, when=None):
        if znc_privmsg:
            try:
                if self.server not in self.channel_messages:
                    self.channel_messages[self.server] = {}
                if target not in self.channel_messages[self.server]:
                    self.channel_messages[self.server][target] = []
                self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                self.log_message(self.server_name, target, sender, message, is_sent=False, when=when)
                user_mention = self.is_it_a_mention(message)
                if not user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
                elif user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
            except Exception as e:
                logging.error(f"Error1 in handle_channel_message: {e}")

        elif target != self.current_channel and self.server_name in self.gui.popped_out_channels and target not in self.gui.popped_out_channels[self.server_name]:
            try:
                if self.server not in self.channel_messages:
                    self.channel_messages[self.server] = {}
                if target not in self.channel_messages[self.server]:
                    self.channel_messages[self.server][target] = []
                self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                self.log_message(self.server_name, target, sender, message, is_sent=False, when=when)
                user_mention = self.is_it_a_mention(message)
                if not user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
                elif user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
            except Exception as e:
                logging.error(f"Error2 in handle_channel_message: {e}")

        else:
            try:
                if self.server not in self.channel_messages:
                    self.channel_messages[self.server] = {}
                if target not in self.channel_messages[self.server] and target != self.nickname:
                    self.channel_messages[self.server][target] = []
                self.save_message(self.server, target, sender, message, mode_symbol, is_sent=False, timestamp=timestamp)
                self.log_message(self.server_name, target, sender, message, is_sent=False, when=when)

                if self.server_name in self.gui.popped_out_channels and target not in self.gui.popped_out_channels[self.server_name]:
                    self.display_message(timestamp, sender, message, target, mode_symbol, is_direct=False)
                else:
                    await self.pip_to_pop_out(timestamp, sender, message, target, mode_symbol)
            except Exception as e:
                logging.error(f"Error3 in handle_channel_message: {e}")

    def update_nickname_colors(self, nickname, NICK=False, JOIN=False):
        if JOIN == True:
            if nickname not in self.gui.nickname_colors:
                if not self.gui.generate_nickname_colors:
                    self.gui.nickname_colors[nickname] = self.gui.window_fg
                else:
                    # Generate a random hex color string
                    if nickname == self.nickname:
                        self.gui.nickname_colors[nickname] = self.gui.main_nickname_color
                    else:
                        new_color = self.gui.generate_random_color()
                        # Store the new color in the nickname_colors dictionary
                        self.gui.nickname_colors[nickname] = new_color
                self.gui.schedule_nickname_colors_save(bak_check=True)
                
        elif NICK == True:
            try:
                old_nick, new_nick = nickname
            except ValueError:
                return

            # Check if the old nickname has a color assigned
            if old_nick in self.gui.nickname_colors:
                old_color = self.gui.nickname_colors.get(old_nick)
                self.gui.nickname_colors[new_nick] = old_color
                del self.gui.nickname_colors[old_nick]
                self.gui.schedule_nickname_colors_save(bak_check=True)

    def _nickname_color_key(self, nickname_colors, lower_nickname):
        """Find the key in nickname_colors that matches a nick ignoring case, or None."""
        cache = self._nick_color_index
        if cache is None or cache[0] is not nickname_colors or cache[1] != len(nickname_colors):
            index = {}
            for key in nickname_colors:
                index.setdefault(key.lower(), key)  # The first match wins, as the old scan did
            cache = self._nick_color_index = (nickname_colors, len(nickname_colors), index)

        key = cache[2].get(lower_nickname)
        if key is not None and key in nickname_colors:
            return key

        # The index can be stale. A rename removes one key and adds another, so the length stays the same.
        for key in nickname_colors:
            if key.lower() == lower_nickname:
                self._nick_color_index = None
                return key
        return None

    def ansi_color_nickname(self, nickname: str) -> str:
        """
        Retrieves the hex color for a nickname, converts it to 24-bit ANSI SGR 
        codes, and wraps the nickname in the coloring sequence.
        """
        try:
            # Safety check for the nickname input
            if not nickname:
                return ""

            # Safely access the dictionary to avoid AttributeError if gui is None
            nickname_colors = getattr(self.gui, 'nickname_colors', {})
            fallback_color = getattr(self.gui, 'window_fg', '#FFFFFF')

            # Your own nickname always uses the colour chosen in the GUI settings. A colour saved for it earlier
            # (often a random one, made before the client knew its own nick) must not override that choice.
            main_color = getattr(self.gui, 'main_nickname_color', None)
            if (main_color and getattr(self.gui, 'generate_nickname_colors', False) and self.nickname
                    and self.casefold(nickname) == self.casefold(self.nickname)):
                hex_color = main_color
            else:
                # Exact match first. Fall back to a case-insensitive lookup.
                hex_color = nickname_colors.get(nickname)
                if hex_color is None:
                    color_key = self._nickname_color_key(nickname_colors, nickname.lower())
                    hex_color = nickname_colors.get(color_key, fallback_color)

            ansi_start = _ansi_color_start(hex_color)
            if ansi_start is None:
                return nickname

            return f"{ansi_start}{nickname}\x1b[0m"

        except Exception as e:
            print(f"Error in ansi_color_nickname: {e}")
            return nickname

    def save_message(self, server, target, sender, message, mode_symbol, is_sent, timestamp=None):
        """Store a line in the history. ``timestamp`` is the formatted time of the message (the
        server-time tag for a replayed line). Without it the line gets the time it arrived."""
        if timestamp is None:
            timestamp = datetime.now().strftime('[%H:%M:%S] ')
        gmessage = self.color_message_mentions(target, message)
        
        # Determine the target for the message list (channel or sender/target for DM)
        if self.is_direct_message(target):
            key = sender
            # The sender is the one who will be colored
            colored_name = self.ansi_color_nickname(sender)
        else:
            key = target
            # The sender is the one who will be colored
            colored_name = self.ansi_color_nickname(sender)

        # Ensure the message list exists
        message_list = self.history_for(key, server)
        
        # Construct the final message using the colored name
        if self.use_time_stamp == True:
            message_list.append(f"{timestamp}<{mode_symbol}{colored_name}> {gmessage}\n")
        elif self.use_time_stamp == False:
            message_list.append(f"<{mode_symbol}{colored_name}> {gmessage}\n")

    def is_it_a_mention(self, message):
        """True if the message contains our nickname as a whole nick, ignoring case.

        This is the one mention test. Highlighting and /mentions both use it, so they agree.
        'Bob' matches 'Bob: hi' but not 'Bobby'. IRC nicks can hold [ ] \\ ` ^ { | } - and _,
        so those count as part of a nick and \\b isn't used.
        """
        if not self.nickname:
            return False
        nick_chars = r"A-Za-z0-9_\-\[\]\\`^{|}"
        pattern = rf"(?<![{nick_chars}]){re.escape(self.nickname)}(?![{nick_chars}])"
        return re.search(pattern, message, re.IGNORECASE) is not None

    def get_mode_symbol(self, modes):
        """Return the combined symbols for a list of IRC modes, e.g. ['o', 'v'] -> '@+'."""
        if not self.display_user_modes or not modes:
            return ''
        return ''.join(self.mode_to_symbol.get(mode, '') for mode in modes)

    def get_user_mode(self, user, channel):
        """Return the user's modes for the given channel as a list, highest rank first."""
        if not self.display_user_modes:
            return []
        user_modes = self.user_modes.get(channel, {}).get(user, set())
        # Sets are unordered. Sort by the server's prefix order so the symbols come out the same every time.
        order = list(self.mode_to_symbol)
        return sorted(user_modes, key=lambda m: order.index(m) if m in order else len(order))

    def display_message(self, timestamp, sender, message, target, mode_symbol, is_direct=False):
        try:
            # Get the ANSI-colored version of the sender's nickname
            colored_sender = self.ansi_color_nickname(sender)

            if target == self.current_channel and self.gui.irc_client == self:
                gmessage = self.color_message_mentions(target, message)
                # Use the colored sender in the final message string
                if self.use_time_stamp:
                    final_message = f"{timestamp}<{mode_symbol}{colored_sender}> {gmessage}\n"
                else:
                    final_message = f"<{mode_symbol}{colored_sender}> {gmessage}\n"
                        
                # Pass the complete, ANSI-encoded string to the GUI widget
                self.show_text(final_message, store=False)

            elif sender == self.current_channel and self.gui.irc_client == self:
                #gmessage = self.color_message_mentions(target, message)
                if is_direct:
                    # For DM, mode_symbol is often not used, but we'll use the colored_sender
                    if self.use_time_stamp:
                        final_message = f"{timestamp}<{colored_sender}> {message}\n"
                    else:
                        final_message = f"<{colored_sender}> {message}\n"
                        
                    self.show_text(final_message, store=False)

            else:
                user_mention = self.is_it_a_mention(message)
                    
                # The highlighting logic typically doesn't display the message directly, 
                # but saves it and potentially triggers a notification.
                if not user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
                else:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
                    
        except Exception as e:
            logging.error(f"Error in display_message: {e}")

    def highlight_channel_if_not_current(self, target, sender, user_mention):
        highlighted_channel = target
        if self.is_direct_message(target):
            highlighted_channel = sender

        # Find the channel's index in joined_channels, if it exists
        if highlighted_channel in self.joined_channels and user_mention == False:
            channel_idx = self.joined_channels.index(highlighted_channel)
            self.save_highlight(highlighted_channel, channel_idx, is_mention=False)
            self._highlight_channel_by_name(highlighted_channel, channel_idx)
        elif highlighted_channel in self.joined_channels and user_mention == True:
            channel_idx = self.joined_channels.index(highlighted_channel)
            self.highlight_channel(highlighted_channel)
            self.save_highlight(highlighted_channel, channel_idx, is_mention=True)

    def _highlight_channel_by_name(self, highlighted_channel, joined_idx):
        try:
            # Attempt to find the channel in the GUI listbox and highlight it
            if self.gui.irc_client == self:
                if highlighted_channel != self.current_channel:
                    for idx in range(self.gui.channel_selector_list.count()): 
                        if self.gui.channel_selector_list.item(idx).text() == highlighted_channel:
                            current_bg = self.gui.channel_selector_list.item(idx).background().color().name()
                            if current_bg != '#ff0000':
                                self.gui.channel_selector_list.item(idx).setBackground(QColor(self.activity_note_color))
                            break
        except Exception as e:
            logging.error(f"Error0 in _highlight_channel_by_name: {e}")

    def save_highlight(self, channel, joined_index, is_mention):
        # Initialize highlighted_channels for server_name if not already done
        try:
            if self.server_name not in self.highlighted_channels:
                self.highlighted_channels[self.server_name] = {}

            current_highlight = self.highlighted_channels[self.server_name].get(channel)

            if is_mention and self.gui.irc_client == self:
                self.highlighted_channels[self.server_name][channel] = {'index': joined_index, 'bg': self.mention_note_color}
            elif is_mention and self.gui.irc_client != self:
                self.highlighted_channels[self.server_name][channel] = {'index': joined_index, 'bg': self.mention_note_color}
            else:
                if not current_highlight and is_mention == False:
                    self.highlighted_channels[self.server_name][channel] = {'index': joined_index, 'bg': self.activity_note_color}
                elif current_highlight['bg'] != self.mention_note_color:
                    self.highlighted_channels[self.server_name][channel] = {'index': joined_index, 'bg': self.activity_note_color}
        except Exception as e:
            logging.error(f"Exception in save_highlight: {e}")

    def sort_users(self, users, channel):
        try:
            self.channel_users[channel] = []
            sorted_users = []
            current_modes = self.user_modes.get(channel, {})

            raw_users = []
            for user_with_possible_mode in users:
                detected_modes = set()
                for mode, symbol in self.mode_to_symbol.items():
                    if user_with_possible_mode.startswith(symbol):
                        detected_modes.add(mode)
                        user_with_possible_mode = user_with_possible_mode[len(symbol):]

                # Update the user's modes in the current_modes dictionary
                if detected_modes:
                    if user_with_possible_mode in current_modes:
                        current_modes[user_with_possible_mode].update(detected_modes)
                    else:
                        current_modes[user_with_possible_mode] = detected_modes

                raw_users.append(user_with_possible_mode)

            # Now, for each raw user, apply the highest-priority mode
            mode_priority = list(self.mode_to_symbol.keys())
            for user in raw_users:
                modes = current_modes.get(user, set())

                # Pick the highest priority mode for the user
                chosen_mode = None
                for priority_mode in mode_priority:
                    if priority_mode in modes:
                        chosen_mode = priority_mode
                        break

                mode_symbol = self.mode_to_symbol.get(chosen_mode, "")
                sorted_users.append(f"{mode_symbol}{user}")

            # Sort the user list based on the mode symbols
            sorted_users = sorted(
                sorted_users,
                key=lambda x: (mode_priority.index(next((m for m, s in self.mode_to_symbol.items() if s == x[0]), None)) if x and x[0] in self.mode_to_symbol.values() else len(mode_priority),x,))


            # Update the user modes dictionary and the channel_users list
            self.user_modes[channel] = current_modes
            self.channel_users[channel] = sorted_users
            return sorted_users

        except Exception as e:
            logging.error(f"Error in sort_users: {e}")

    def pipe_mode_to_pop_out(self, message, target):
        if (self.server_name, target) in self.gui.pop_out_windows:
            try:
                window_list = self.gui.pop_out_windows.get((self.server_name, target))
                window = window_list[1] if window_list else None
                formatted_message = f"{message.strip("\n")}"
                if window != None:
                    window.insert_text(formatted_message)
                return
            except Exception as e:
                logging.error(f"Exception in pipe_mode_to_pop_out: {e}")

    def _log_channel_message(self, channel, message):
        if channel != self.nickname:
            if channel == self.current_channel and self.gui.irc_client == self:
                if self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                    self.show_text(f"{message}", store=False)

            if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                self.pipe_mode_to_pop_out(message, channel)
            if self.server not in self.channel_messages:
                self.channel_messages[self.server] = {}
            if channel not in self.channel_messages[self.server]:
                self.channel_messages[self.server][channel] = []
            self.channel_messages[self.server][channel].append(message)

    def update_user_selector_list(self, channel):
        current_users = self.channel_users.get(channel, [])
        sorted_users = self.sort_users(current_users, channel)

        # Remove duplicates from the sorted_users list
        unique_users = list(dict.fromkeys(sorted_users))

        # Only update the user listbox if the channel is the currently selected channel
        if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
            # Update the Tkinter Listbox to reflect the current users in the channel
            self.gui.user_selector_list.clear()  # Clear existing items
            for user in unique_users:
                self.gui.user_selector_list.addItem(user)
            self.gui.highlight_away_users()
            self.gui.update_users_label()

        if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
            try:
                window_list = self.gui.pop_out_windows.get((self.server_name, channel))
                window = window_list[1] if window_list else None
                if window != None:
                    window.update_gui_user_list(channel)
                    window.update_user_label()

            except Exception as e:
                logging.error(f"Error2 Updating Popped Out User List Box or Label: {e}")

    def get_mode_lists(self):
        try:
            self.mode_values = list(self.mode_to_symbol.values())
            return
        except Exception as e:
            logging.error(f"Error in get_mode_lists: {e}")
            return

    # What a server sends for a user who is not logged in: 0 in a WHOX reply, * in an
    # extended-join JOIN or an ACCOUNT message.
    NO_ACCOUNT = frozenset({'0', '*'})

    def cache_accountname(self, nick, accountname):
        """
        Remember the account a nick is logged in to, or forget the nick when it has none.

        The account WHO reported for the nick, which the User Data window shows, follows it. Without
        that the window would keep the account from the last WHOX reply after a login or logout.
        """
        real = bool(accountname) and accountname not in self.NO_ACCOUNT
        if real:
            self.account_cache[nick] = accountname
        else:
            self.account_cache.pop(nick, None)
        who_data = self.who_user_data.get(nick)
        if who_data is not None:
            who_data["account"] = accountname if real else ""

    def _who_reply_data_handler(self, away_status, nickname):
        # Add the user to the away dictionary if they are marked as Away
        if away_status == "Away" and nickname not in self.away_users_dict:
            self.away_users_dict[nickname] = ''

        # Remove the user from the away dictionary if they are marked as Active
        if away_status == "Active" and nickname in self.away_users_dict:
            del self.away_users_dict[nickname]

    def whois_display(self, whois_response):
        try:
            whois_channel = f"!WHOIS!"
            if whois_channel not in self.joined_channels:
                self.joined_channels.append(whois_channel)
                if whois_channel not in self.cap_who_for_chan:
                    self.cap_who_for_chan.append(whois_channel)
                self.update_gui_channel_list()
                self.gui.update_channel_label()

            # Add data to the channel history
            self.history_for(whois_channel).append(f"{whois_response}\n")

            self.whois_user_request = False

        except Exception as e:
            logging.error(f"Exception in whois_display: {e}")

    async def save_whois_to_file(self, nickname):
        """Save WHOIS data for a given nickname to a file."""
        # Construct the full path for the WHOIS directory
        record = self.whois_data.get(nickname)
        if not record:
            return
        nickname = self.sanitize_save_text(nickname)
        whois_directory = os.path.join(G_CONFIG_DIR, 'whois')

        # Create the WHOIS directory if it doesn't exist
        os.makedirs(whois_directory, exist_ok=True)

        # Construct the full path for the whois file inside the WHOIS directory
        filename = os.path.join(whois_directory, f'whois_{nickname}.txt')

        with open_private(filename, 'w') as file:
            for key, value in record.items():
                file.write(f"{key}: {value}\n")

            # Generate and append the /ignore suggestion
            ignore_suggestion = f"*!{record.get('Username', '*')}@{record.get('Hostname', '*')}"
            file.write(f"\nSuggested /ignore mask: {ignore_suggestion}\n")

    def channel_nick(self, channel, nickname):
        """The nickname as the channel's user list holds it, whatever capitals the line used.

        A MODE or KICK names the nick as the server sends it, and servers differ: some send the spelling the
        operator typed. The user list, the modes and the symbols are kept under the spelling from NAMES.
        """
        folded = self.casefold(nickname)
        for entry in self.channel_users.get(channel, []):
            bare = entry.lstrip(''.join(self.mode_values))
            if self.casefold(bare) == folded:
                return bare
        return nickname

    def forget_channel_users(self, channel):
        """Drop who is in a channel and what status they hold, once we are no longer in it.

        The list is only valid while we are in the channel. Keeping it means a rejoin starts from
        a list that still has everyone who left in the meantime, with their old op and voice flags.
        """
        self.channel_users.pop(channel, None)
        self.user_modes.pop(channel, None)
        self.names_pending.discard(channel)

    async def remove_kicked_channel(self, channel):
        self.forget_channel_users(channel)
        if channel in self.joined_channels:
            self.joined_channels.remove(channel)

            # Remove the channel entry from the highlighted_channels dictionary
            if self.server_name in self.highlighted_channels:
                self.highlighted_channels[self.server_name].pop(channel, None)

            self.update_gui_channel_list()

    # Seconds to wait before each rejoin after a kick, and how long kicks are counted. A channel that kicks us
    # again and again is left alone after the last delay, instead of being rejoined for ever.
    REJOIN_DELAYS = (1, 5, 15)
    REJOIN_WINDOW_SECONDS = 120

    async def auto_rejoin_channel(self, channel):
        await self.remove_kicked_channel(channel)
        key = self.casefold(channel)
        now = time.monotonic()
        recent = [stamp for stamp in self.rejoin_times.get(key, []) if now - stamp < self.REJOIN_WINDOW_SECONDS]
        if len(recent) >= len(self.REJOIN_DELAYS):
            self.rejoin_times[key] = recent
            self.show_text(f"Kicked from {channel} again and again. Not rejoining. Type /join {channel} to try again.\n")
            return
        delay = self.REJOIN_DELAYS[len(recent)]
        recent.append(now)
        self.rejoin_times[key] = recent
        await asyncio.sleep(delay)
        if self.writer is None or any(self.casefold(name) == key for name in self.joined_channels):
            return  # Disconnected meanwhile, or the user has already joined again.
        await self.join_channel(channel)

    def parse_prefix(self, prefix):
        """
        Parse :nick!user@host into (nick, user_host)
        """
        try:
            nick, user_host = prefix.split('!', 1)
            return nick, user_host
        except Exception as e:
            logging.error(f"Error in parse_prefix: {e}")

    @staticmethod
    def disconnect_reason(error, timeout_seconds=None):
        """Say why a read failed, in words fit for a QUIT reason. str(error) and strerror are often empty or None."""
        if isinstance(error, asyncio.TimeoutError) and timeout_seconds:
            return f"Read timeout ({timeout_seconds} seconds)"
        reason = getattr(error, "strerror", None) or str(error)
        if not reason or "None" in reason.split():  # str(OSError(None, None)) is "[Errno None] None".
            reason = type(error).__name__
        return " ".join(reason.split())[:200]  # One line, so it can't carry a second command.

    async def handle_incoming_message(self, config_file):
        buffer = ""
        current_users_list = []
        current_channel = ""
        timeout_seconds = 256

        while self.loop_running:
            try:
                if self.log_on:
                    logging.debug("Waiting for data...")
                # Bytes the welcome loop read but didn't process (it returns early) are handled first.
                pending, self._rx_leftover = self._rx_leftover, ""
                from_welcome = bool(pending)
                if pending:
                    data = pending.encode('UTF-8')  # Already decoded text. It skips the decoder, which may hold half a character of what comes next.
                else:
                    if self.reader is None:
                        if self.disconnect_requested or not self.loop_running:
                            break
                        raise ConnectionError("No active connection")
                    data = await asyncio.wait_for(self.reader.read(4096), timeout_seconds)
                if self.log_on:
                    logging.debug(f"Data received: {self.hide_received(data)}...")

            except asyncio.TimeoutError as e:
                reason = self.disconnect_reason(e, timeout_seconds)
                self.show_text(f"Disconnected: {reason}\n")
                logging.warning(f"TimeoutError Caught In handle_incoming_message: {reason}")
                await self.send_message(f'QUIT :{reason}')
                await self.reconnect(config_file)
                buffer = ""  # Half a line from the old socket has no end on the new one.
                continue

            except OSError as e:
                logging.error(f"OS ERROR Caught In handle_incoming_message: {e.errno} - {e.strerror}")
                reason = self.disconnect_reason(e)
                self.show_text(f"Disconnected: {reason}\n")
                await self.send_message(f'QUIT :{reason}')
                await self.reconnect(config_file)
                buffer = ""  # Half a line from the old socket has no end on the new one.
                continue

            except asyncio.CancelledError:
                self.loop_running = False
                logging.info("Exiting handle_incoming_message loop.")
                break

            if not data:
                logging.info("No data received")
                await self.send_message(f'QUIT :No Data')
                await self.reconnect(config_file)
                buffer = ""  # Half a line from the old socket has no end on the new one.
                continue

            try:
                decoded_data = data.decode('UTF-8', errors='ignore') if from_welcome else self.decode_received(data)
                if self.log_on:
                    logging.debug(f"Decoded data: {self.hide_received(decoded_data)}...")
                cleaned_data = decoded_data.replace("\x1b[?25h", "").replace("\x1b[?7h", "").replace("\x06", "").replace("\a", "") #Strip unrequired ANSI controls.
                if self.log_on:
                    logging.debug(f"Cleaned data (post ASCII-6 removal): {self.hide_received(cleaned_data)}...")

                if not self.use_colors:
                    cleaned_data = re.sub(r'\x03(?:\d{1,2}(?:,\d{1,2})?)?', '', cleaned_data)
                    if self.log_on:
                        logging.debug(f"Cleaned data (post color removal): {self.hide_received(cleaned_data)}...")

                buffer += cleaned_data  # Append new data to the buffer
                if self.log_on:
                    logging.debug(f"Buffer updated: {self.hide_received(buffer)}...")

            except Exception as e:
                logging.exception(f"Exception occurred during data processing: {e}")
                continue

            if rude_ircutil.drop_runaway(buffer) != buffer:
                logging.error("Dropped a run of data with no line break. The server is not sending IRC lines.")
                self.show_text("Dropped a very long run of data with no line break from the server.\n")
                buffer = ""

            while "\n" in buffer:
                line, buffer = rude_ircutil.split_line(buffer)

                try:
                    if len(line.strip()) == 0:
                        if self.log_on:
                            logging.info(f"Debug: Received an empty or whitespace-only line: '{line}'\n")
                        continue

                    if self.log_on:
                        logging.info(f"Debug: About to tokenize the line - '{self.hide_received(line)}'")

                    tokens = irctokens.tokenise(line)
                except ValueError as e:
                    self.show_text(f"ValueError in handle_incoming_message: {e}\n")
                    logging.error(f"ValueError in handle_incoming_message: {e} line: {line}")
                    continue
                except IndexError as ie:
                    self.show_text(f"IndexError in handle_incoming_message: {ie}. Line: '{line}'\n")
                    logging.error(f"IndexError in handle_incoming_message: {ie}. Line: '{line}'")
                    continue
                started = time.monotonic()
                try:
                    self.read_account_tag(tokens)
                    match tokens.command:
                        case command if command in self._INFO_REPLIES: self.prtcl_info_reply(tokens)
                        case "ERROR" | "250" | "266" | "305" | "306" | "346" | "347" | "348" | "349" | "367" | "368" | "381" | "391" | "431" | "461" | "477" | "728" | "729": self.bprtcl_to_client(tokens)
                        case "KILL" | "WALLOPS" | "263" | "307" | "324" | "328" | "329" | "341" | "378" | "379" | "396" | "403" | "404" | "432" | "442" | "443" | "464" | "472" | "482" | "487" | "716" | "900": await self.bprtcl_to_server(tokens)
                        case "301" | "310" | "311" | "312" | "313" | "317" | "318" | "319" | "320" | "330" | "335" | "338" | "275" | "276" | "671": await self.bprtcl_whois_replies(tokens)
                        case "FAIL" | "WARN" | "NOTE": self.prtcl_standard_reply(tokens)
                        case "BATCH": self.prtcl_BATCH(tokens)
                        case "TAGMSG": pass  # Tag-only messages, such as typing notices, are not shown.
                        case "315" | "352" | "354": await self.bprtcl_who_replies(tokens)
                        case "ACCOUNT": self.prtcl_ACCOUNT(tokens)
                        case "AWAY": self.prtcl_AWAY(tokens)
                        case "CAP": await self.prtcl_CAP(tokens)
                        case "CHGHOST": self.prtcl_CHGHOST(tokens)
                        case "SETNAME": self.prtcl_SETNAME(tokens)
                        case "INVITE": await self.prtcl_INVITE(tokens)
                        case "730": self.prtcl_monitor_online(tokens)
                        case "731": self.prtcl_monitor_offline(tokens)
                        case "732" | "733": pass  # The answer to MONITOR L, which is never asked.
                        case "734": self.prtcl_monitor_full(tokens)
                        case "JOIN": self.prtcl_JOIN(tokens)
                        case "KICK": await self.prtcl_KICK(tokens)
                        case "MODE": self.prtcl_MODE(tokens)
                        case "NICK": await self.prtcl_NICK(tokens)
                        case "NOTICE": self.prtcl_NOTICE(tokens)
                        case "PART": self.prtcl_PART(tokens)
                        case "PING": await self.send_message(f'PONG {tokens.params[0]}')
                        case "PONG": self.prtcl_PONG(tokens)
                        case "PRIVMSG": await self.prtcl_PRIVMSG(tokens)
                        case "QUIT": self.prtcl_QUIT(tokens)
                        case "001": pass
                        case "002" | "003" | "004" | "251" | "252" | "253" | "254" | "255" | "265":
                            self.server_message_handler(tokens)
                            if self.expecting("lusers"):
                                self.show_text(f"{self.server_name}: {self.reply_text(tokens)}\n", store=False)
                        case "005": pass
                        case "321": pass
                        case "322":
                            await self.prtcl_322(tokens)
                            try:
                                await self.gui.channel_window.update_channel_info(tokens.params[1], tokens.params[2], tokens.params[3])
                            except Exception as e:
                                logging.error(f"Error updating channel_window.update_channel_info: {e}")
                        case "323":  await self.prtcl_323()
                        case "331" | "332" | "333" | "TOPIC": self.bprtcl_topic(tokens)
                        case "353": self.prtcl_353(tokens)
                        case "366": self.prtcl_366(tokens)
                        case "372": self.prtcl_372(tokens)
                        case "375": self.prtcl_375(tokens)
                        case "376": self.prtcl_376(tokens)
                        case "401": self.prtcl_401(tokens)
                        case "412": pass
                        case "433": await self.prtcl_433(tokens)
                        case "473" | "475" | "474" | "471": self.m_prtcl_ChannelJoinUnable(tokens)
                        case "476" | "479": await self.m_prtcl_BadChannelName(tokens)
                        case _:
                            if self.log_on:
                                logging.error(f"Unhandled Token command in handle_incoming_message: {tokens.command}.")
                                logging.error(f"Unhandled Token in handle_incoming_message: {tokens}")
                                logging.error(f"Unhandled Line in handle_incoming_message: {line}")
                            self.prtcl_unhandled(tokens, line)
                except Exception as e:
                    self.report_handler_failure(tokens, line, e)
                self.watch_latency(tokens, started)

    SLOW_HANDLER_SECONDS = 0.25   # A handler slower than this is logged: it holds up every line behind it.
    BEHIND_SECONDS = 5            # Chat this far behind its server-time stamp is logged, at most once a minute.

    def watch_latency(self, tokens, started):
        """Log what would explain a delay in incoming chat: a slow handler, or lines that arrive late.

        A handler that takes a long time holds up every line behind it. A line that arrives long after
        the server stamped it was held up before it reached us: by the network, by the server (a large
        WHO reply is sent ahead of chat), or by us. The two messages together tell which. Checking the
        clock against the server's stamp assumes the two clocks agree to within a second or so.
        """
        try:
            now = time.monotonic()
            spent = now - started
            if spent > self.SLOW_HANDLER_SECONDS:
                logging.warning(f"Slow handler: {tokens.command} took {spent * 1000:.0f} ms. Lines behind it waited.")
            if tokens.command in ("PRIVMSG", "NOTICE") and now - getattr(self, "_behind_logged", -60) >= 60:
                stamped = self.message_time(tokens)  # Aware when the server gave a stamp, naive when it is just now.
                behind = (datetime.now(stamped.tzinfo) - stamped).total_seconds()
                if behind > self.BEHIND_SECONDS:
                    self._behind_logged = now
                    logging.warning(f"Chat is arriving {behind:.0f} s after the server stamped it ({tokens.command}). "
                                    f"The last handler took {spent * 1000:.0f} ms.")
        except Exception as e:
            logging.error(f"Error in watch_latency: {e}")

    def report_handler_failure(self, tokens, line, error):
        """A handler raised. The loop goes on, but the failure is logged with its traceback and the line that caused it.

        The user is told once per command and connection, so one broken handler cannot fill the chat.
        """
        command = getattr(tokens, "command", "?")
        logging.error(f"Handler for {command} failed: {error!r}. Line: {self.hide_secrets(line)}", exc_info=error)
        if command not in self.handler_failures:
            self.handler_failures.add(command)
            self.show_text(f"Could not handle a {command} line from the server ({type(error).__name__}). Details are in the log.\n", store=False)

    # SASL numerics outside 400-599 that report a failure.
    _ERROR_NUMERICS = frozenset({"902", "904", "905", "906"})

    @staticmethod
    def _is_numeric(command):
        return len(command) == 3 and command.isdigit()

    @classmethod
    def _is_error_numeric(cls, command):
        return cls._is_numeric(command) and (400 <= int(command) <= 599 or command in cls._ERROR_NUMERICS)

    @staticmethod
    def reply_text(tokens):
        """The readable part of a numeric reply: everything after our own nickname."""
        params = tokens.params[1:]
        if len(params) > 1:
            return f"{' '.join(params[:-1])}: {params[-1]}"
        return ' '.join(params) or tokens.command

    # Replies to the server information commands. A group's lines are shown in the chat only while
    # the user is waiting for them, so the same lines at connect time stay in the server window.
    # A group of None is always shown.
    _INFO_REPLIES = {
        **{code: "admin" for code in ("256", "257", "258", "259")},
        **{code: "info" for code in ("371", "374")},
        "351": "version",
        **{code: "stats" for code in ("211", "212", "213", "214", "215", "216", "217", "218", "219",
                                      "241", "242", "243", "244", "245", "246", "247", "248", "249")},
        **{code: None for code in ("710", "711", "712", "713", "714")},  # KNOCK
    }

    def expect_reply(self, group, seconds=20):
        """Show the next replies of this group in the chat, for a short while."""
        self.solicited[group] = time.monotonic() + seconds

    def expecting(self, group):
        return self.solicited.get(group, 0) > time.monotonic()

    def prtcl_info_reply(self, tokens):
        """Show one reply to /admin, /info, /version, /stats or /knock."""
        message = f"{self.server_name}: {self.reply_text(tokens)}\n"
        group = self._INFO_REPLIES[tokens.command]
        if group is None or self.expecting(group):
            self.show_text(message, store=False)
        self.add_server_message(message)

    def prtcl_unhandled(self, tokens, line):
        """Show a server line that has no handler, so it is never dropped silently.

        Numerics go to the chat (errors) or the server window (the rest). Other commands from a
        server (a source without a '!') go to the server window as raw text. The source is read
        from the line itself, because servers often send from a different name than the one
        in the config, such as a node of the network.
        """
        command = tokens.command
        if self.log_on:
            logging.warning(f"Unhandled line from {self.server_name}: {line}")

        if self._is_numeric(command):
            message = f"{self.server_name}: {self.reply_text(tokens)}"
            if self._is_error_numeric(command):
                self.show_text(f"{message}\n", store=False)
            self.add_server_message(f"{message}\n")
        elif tokens.source and '!' not in tokens.source:
            self.handle_server_message(line)

    def sanitize_save_text(self, text):
        #gotta remove any characters that are not alphanumeric or allowed special characters
        return re.sub(r'[^\w\-\[\]{}^`|]', '_', text)

    def log_message(self, server, channel, sender, message, is_sent=False, is_action=False, when=None):
        """
        Logs your chats for later use.

        ``is_action`` marks a ``/me`` line, which is written as ``* nick text``. It is told by the
        caller, because a message that merely starts with ``* `` is ordinary text.

        ``when`` is the time the message was sent, from the server-time tag. A line a bouncer replays
        carries its old time, and that is what the log must show. Without it the line gets the time now.
        """
        if not self.use_logging:
            return
        timestamp = (when or datetime.now()).strftime('%Y-%m-%d %H:%M:%S')

        # Split the message into lines
        lines = message.split("\n")

        # Who said it: you for a line you sent, otherwise the sender.
        speaker = self.nickname if is_sent else sender

        # Construct the log line
        if is_action:
            log_line = f'[{timestamp}] * {speaker} {lines[0]}\n'
        else:
            log_line = f'[{timestamp}] <{speaker}> {lines[0]}\n'

        # Add the subsequent lines without timestamp
        for line in lines[1:]:
            if is_action:
                log_line += f'           {line}\n'
            else:
                log_line += f'           <{speaker}> {line}\n'

        # Determine script directory
        logs_directory = os.path.join(G_CONFIG_DIR, 'Logs')

        try:
            if channel == self.nickname:
                channel = sender
            # Construct the full path for the log file inside the Logs directory
            filename = log_file_path(logs_directory, server, channel)

            # A background thread creates the folder and writes the line, so this returns at once.
            write_log_line(filename, log_line)
        except Exception as e:
            logging.error(f"Error logging message: {e}")

    def history_for(self, name, server=None):
        """The stored lines for a tab. Makes the server's entry and the tab's list if they're missing.

        ``load_channel_messages`` leaves ``channel_messages`` empty when there is no saved history,
        so ``channel_messages[server]`` can't be assumed to exist.
        """
        return self.channel_messages.setdefault(server or self.server, {}).setdefault(name, [])

    def dm_name(self, nickname):
        """The name of the private chat tab for ``nickname``.

        Nicknames are case-insensitive, so ``nickserv`` and ``NickServ`` are the same user. The tab
        that is already open keeps its name, whichever capitalisation opened it, so one conversation
        never gets two tabs with separate histories and log files. Channels are returned as given.
        """
        if not nickname or nickname.startswith(tuple(self.chantypes)):
            return nickname
        wanted = self.casefold(nickname)
        for name in (*self.dm_list, *self.joined_channels):
            if not name.startswith(tuple(self.chantypes)) and self.casefold(name) == wanted:
                return name
        return nickname

    def open_dm(self, nickname):
        nickname = self.dm_name(nickname)
        # Add the DM to the appropriate lists
        if nickname not in self.joined_channels:
            self.joined_channels.append(nickname)
        if nickname not in self.cap_who_for_chan:
            self.cap_who_for_chan.append(nickname)
        if nickname not in self.dm_list:
            self.dm_list.append(nickname)
            spawn(self.save_dm_list(), loop=self.loop)
        self.history_for(nickname)

        self.update_gui_channel_list()
        self.show_text(f"Opened DM with {nickname}.\n")

    def close_dm(self, nickname):
        if nickname.startswith("="):
            self.close_dcc_chat_tab(nickname)  # Closing a DCC chat tab ends the chat
        # Remove the DM from the appropriate lists & dictionaries.
        if nickname in self.joined_channels:
            self.joined_channels.remove(nickname)
        if nickname in self.cap_who_for_chan:
            self.cap_who_for_chan.remove(nickname)
        if self.server_name in self.highlighted_channels:
            self.highlighted_channels[self.server_name].pop(nickname, None)
        if nickname in self.dm_list:
            self.dm_list.remove(nickname)
            spawn(self.save_dm_list(), loop=self.loop)

        # Update the GUI's list of channels
        self.update_gui_channel_list()

        self.gui.force_click()

        # Display a message indicating the DM was closed
        self.show_text(f"Private message with {nickname} closed.\n")

    def forget_channel_state(self, channel):
        """Drop what is kept about a channel we have left: the topic, the WHO mark and the mentions.

        The chat history stays, so reading it or joining again shows it.
        """
        key = self.casefold(channel)
        self.cap_who_for_chan[:] = [name for name in self.cap_who_for_chan if self.casefold(name) != key]
        topics = getattr(self.gui, "channel_topics", {}).get(self.server_name, {})
        for name in [name for name in topics if self.casefold(name) == key]:
            del topics[name]
        for name in [name for name in self.mentions if self.casefold(name) == key]:
            del self.mentions[name]

    async def leave_channel(self, channel, reason):
        # The channel as we hold it. The user may have typed another spelling of the name.
        channel = next((name for name in self.joined_channels if self.casefold(name) == self.casefold(channel)), channel)

        # Tell the server, if there is one to tell.
        if self.writer is not None:
            if reason is not None:
                await self.send_message(f'PART {channel} :{reason}')
            else:
                await self.send_message(f'PART {channel}')

        # The user list and the status flags are only valid while we are in the channel.
        self.forget_channel_users(channel)
        self.forget_channel_state(channel)

        # Remove the channel from joined_channels if it exists
        if channel in self.joined_channels:
            self.joined_channels.remove(channel)

            # Remove the channel entry from the highlighted_channels dictionary
            if self.server_name in self.highlighted_channels:
                self.highlighted_channels[self.server_name].pop(channel, None)

            # Update the GUI's channel list
            self.update_gui_channel_list()
            if self.joined_channels:
                try:
                    self.gui.force_click()
                except TypeError as e:
                    logging.error(f"TypeError in leave_channel: {e}")
                except Exception as e:
                    logging.error(f"Exception in leave_channel: {e}")

    async def connect_to_specific_server(self, server_name):
        config_file = f"{server_name}.rudeserver"
        config_path = os.path.join(G_CONFIG_DIR, config_file)
        check_server = self.gui.server_checker(server_name)
        data = f"Config file '{config_file}' not found."

        # If config_file is found, pass its path to init_client_with_config
        if check_server:
            return
        problem = rude_ircutil.server_name_problem(server_name)
        if problem:
            self.show_text(f"Can't connect to '{server_name}'. {problem}\n")
        elif os.path.exists(config_path):
            await self.gui.init_client_with_config(config_path, server_name)
        else:
            self.show_text(f"{data}\n")

    async def cmd_reconnect(self, args):
        """``/reconnect [server]``: drop the connection and connect again, reading the server file afresh."""
        name = args[1] if len(args) > 1 else (self.server_name or "")
        key = next((k for k in self.gui.clients if k.lower() == name.lower()), None)
        if key is None:
            self.show_text(f"No client found for server {name or '(none)'}\n")
            return
        client = self.gui.clients[key]
        if client.is_connected or client.reconnecting:
            await self.disconnect(key)
        await self.gui.client_connect(key)

    async def disconnect(self, server_name=None):
        if server_name:
            normalized_server_name = server_name.split(" ")[0]
            # Perform a case-insensitive search for the server_name
            matching_key = next((key for key in self.gui.clients if key.lower() == normalized_server_name.lower()), None)

            if matching_key:
                client = self.gui.clients.get(matching_key)
                if client:
                    if not client.is_connected and not client.reconnecting:
                        self.show_text(f"You're not connected to: {client.server_name}\n")
                        return
                    else:
                        client.disconnect_requested = True
                        try:
                            await client.send_message("QUIT")
                        except Exception as e:
                            logging.error(f"Error sending QUIT for {client.server_name}: {e}")
                        client.is_connected = False
                        await client.shutdown_connection()
                        self.gui.update_server_ping(normalized_server_name, ping_time=None)
                        client.reset_state()
                        self.show_text("Disconnected\n")
            else:
                self.show_text(f"No client found for server {normalized_server_name}\n")

    async def register_user_activity(self):
        """Reset the auto away timer and clear away status. Call when the user sends something."""
        if self.use_auto_away:
            self.watcher.update_last_message_time()
        await self.remove_away_status()

    async def remove_away_status(self):
        """Removes the 'away' status and updates the necessary UI elements."""
        if self.nickname in self.away_users_dict:
            del self.away_users_dict[self.nickname]

            self.gui.highlight_away_users()
            await self.send_message("AWAY")
            self.gui.update_users_label()

    def show_file_folder(self, primary_command):
        if primary_command == "logs":
            folder = "Logs"
            folder_path = os.path.join(G_CONFIG_DIR, folder)
        elif primary_command == "macros":
            folder = "Resources/Macros"
            folder_path = os.path.join(G_SOURCE_DIR, folder)
        elif primary_command == "fortunes":
            folder = "Resources/Fortunes"
            folder_path = os.path.join(G_SOURCE_DIR, folder)
        elif primary_command == "swhois":
            folder = "whois"
            folder_path = os.path.join(G_CONFIG_DIR, folder)
        elif primary_command == "sounds":
            folder = "Resources/Sounds"
            folder_path = os.path.join(G_SOURCE_DIR, folder)

        # Check if the fortune list directory exists, if not error out.
        if not os.path.exists(folder_path):
            logging.error(f"{folder_path} Does Not Exist, Cannot Open")
            return

        if platform.system() == 'Windows':
            subprocess.Popen(f'explorer "{folder_path}"')
        elif platform.system() == 'Darwin':  # macOS
            subprocess.Popen(['open', folder_path])
        elif platform.system() == 'Linux':
            # Check if xdg-open is available
            if shutil.which('xdg-open'):
                subprocess.Popen(['xdg-open', folder_path])
            else:
                self.show_text(f"xdg-open is not available {folder} are located: {folder_path}")
                logging.error("xdg-open is not available on this system.")
                return
        else:
            logging.warning(f"Unsupported OS: {platform.system()}")
            return

    async def send_quit(self, message):
        await self.send_message(f"QUIT :{message}")

    async def send_away_notification(self, away_message):
        timestamp = datetime.now().strftime('[%Y-%m-%d %H:%M:%S]')
        if away_message:
            if self.nickname not in self.away_users_dict:
                self.away_users_dict[self.nickname] = away_message
                self.gui.highlight_away_users()
            await self.send_message(f"AWAY :{away_message}")
            self.show_text(f"{away_message}\n")
            self.gui.update_users_label()
        else:
            if self.nickname not in self.away_users_dict:
                self.away_users_dict[self.nickname] = f'Away @ {timestamp}'
                self.gui.highlight_away_users()
            await self.send_message(f"AWAY :Away @ {timestamp}")
            self.gui.update_users_label()

    async def tray_quit(self):
        self.gui.client_shutdown("Client Quit")

    async def command_parser(self, user_input, pop_out=None):
        """Run a slash command. ``pop_out`` is ``(channel, window)`` when it was typed in a pop-out."""
        token = _pop_out_context.set(pop_out) if pop_out is not None else None
        try:
            return await self._run_command(user_input)
        finally:
            if token is not None:
                _pop_out_context.reset(token)

    async def _run_command(self, user_input):
        args = rude_ircutil.CommandWords(user_input[1:]) if user_input.startswith('/') else []
        primary_command = args[0].lower() if args else None

        timestamp = datetime.now().strftime('[%H:%M:%S] ')

        match primary_command:
            case "join":
                if len(args) not in (2, 3):
                    self.show_text("Usage: /join <channel> [key]\n")
                    return
                await self.join_and_who(args[1], args[2] if len(args) == 3 else None)
            case "query": await self.cmd_query(args, timestamp)
            case "dcc": await self.cmd_dcc(args)
            case "cq": self.cmd_cq(args)
            case "op" | "deop" | "voice" | "devoice": await self.cmd_status_mode(primary_command, args)
            case "ban" | "unban": await self.cmd_ban(primary_command, args)
            case "kickban": await self.cmd_kickban(args)
            case "oper": await self.cmd_oper(user_input)
            case "saslkey": self.cmd_saslkey(args)
            case "caps": self.cmd_caps(args)
            case "cancel": self.cmd_cancel()
            case "knock": await self.cmd_knock(user_input)
            case "motd" | "lusers" | "admin" | "info" | "version" | "stats": await self.cmd_server_query(primary_command, args)
            case "search": self.cmd_search(user_input)
            case "quote": # sends raw IRC message to the server
                if len(args) < 2:
                    self.show_text(f"Error: Please provide a raw IRC command after /quote.\n") 
                    return

                raw_command = rude_ircutil.text_after(args, 1)
                await self.send_message(raw_command)
                self.show_text(f"Sent raw command: {raw_command}\n")
            case "mentions":
                if len(args) > 1 and args[1] == "clear":
                    self.mentions.clear()
                    self.show_text(f"All mentions have been cleared.\n")
                elif not self.mentions:
                    self.show_text(f"No mentions found.\n")
                else:
                    self.cmd_mentions()
            case "away": # set the user as away
                if len(args) > 1:
                    away_message = rude_ircutil.text_after(args, 1)
                    self.gui.send_away_to_clients(away_message)
                else:
                    self.gui.send_away_to_clients(away_message=None)
            case "back": await self.remove_away_status()
            case "msg": # send a private message to a user
                if len(args) < 3:
                    # Display an error message if not enough arguments are provided
                    self.show_text(f"Usage: /msg <nickname> <message>\n")
                else:
                    nickname = self.dm_name(args[1])
                    message = rude_ircutil.text_after(args, 2)
                    if not await self.send_user_message(f"PRIVMSG {nickname} :{message}"):
                        return
                    if self.local_echo():
                        self.query_msg_handler(nickname, message, timestamp)
                    if nickname not in self.joined_channels:
                        self.open_dm(nickname)
                    if self.local_echo() or self.casefold(nickname) != self.casefold(self.current_channel or ""):
                        # Under echo-message the private chat shows the line, and a password never goes on screen.
                        shown = message if self.local_echo() else self.visible_text(nickname, message)
                        self.show_text(f'{self.nickname} \x0312(→)\x0F {nickname}: {shown}\n')
            case "ctcp":
                if len(args) < 3:
                    self.show_text(f"Error: Please provide a nickname and CTCP command.\n")
                    return
                target_nick = args[1]
                ctcp_command = args[2]
                await self.send_ctcp_request(target_nick, ctcp_command)
            case "mode":
                await self.cmd_mode(args[1:])
            case "who":
                self.who_user_request = True
                await self.cmd_who(args[1:])
            case "whois": #who is that?
                parts = user_input.split()
                if len(parts) != 2:
                    self.show_text("Usage: /whois <nickname>\n")
                    return
                self.whois_user_request = True
                target = parts[1]
                await self.cmd_whois(target)
            case "part":
                if len(args) < 2:
                    self.show_text("Usage: /part <channel> [reason]\n")
                    return
                channel_name = args[1]
                reason = rude_ircutil.text_after(args, 2) if len(args) > 2 else None
                await self.leave_channel(channel_name, reason)
                self.gui.update_channel_label()
            case "time": await self.send_message(f"TIME")
            case "me": await self.cmd_me(args)
            case "list":
                await self.send_message("LIST")
                # Create the channel list window
                self.gui.show_channel_list_window()
            case "sw":
                if len(args) != 2:
                    return
                channel_name = args[1]
                if channel_name in self.joined_channels and self.server_name in self.gui.popped_out_channels and channel_name not in self.gui.popped_out_channels[self.server_name]:
                    self.gui.pop_out_return(channel_name)
                else:
                    self.show_text(f"Not a member of channel or Channel in Pop Out Window: {channel_name}\n")
            case "topic":
                new_topic = rude_ircutil.text_after(args, 1)
                await self.request_send_topic(new_topic)
            case "names": await self.refresh_user_list_for_current_channel()
            case "banlist":
                channel = args[1] if len(args) > 1 else self.command_channel
                if channel:
                    await self.send_message(f"MODE {channel} +b")
            case "invitelist" | "exceptlist" | "quietlist":
                await self.request_channel_list(primary_command, args[1] if len(args) > 1 else self.command_channel)
            case "nick":
                if len(args) < 2:
                    self.show_text(f"Error: Please provide a new nickname.\n")
                    return
                new_nick = args[1]
                if len(new_nick) > self.nicknamelen:
                    self.show_text(f"Error: New nickname is too long. Max Characters Allowed: {self.nicknamelen}\n")
                    return
                await self.change_nickname(new_nick, is_from_token=False)
            case "ping":
                if len(args) > 1:
                    user = args[1]
                    if user:
                        await self.ping_user(user)
                else:
                    await self.ping_server()
            case "quit":
                self.gui.client_shutdown(rude_ircutil.text_after(args, 1) or None)
                return
            case "help": self.display_help()
            case "fortune": await self.cmd_fortune(args[1] if len(args) > 1 else None)
            case "cowsay": await self.cmd_cowsay(args)
            case "ignore": await self.ignore_user(args)
            case "unignore": await self.unignore_user(args)
            case "kick": await self.cmd_kick(args)
            case "invite": await self.cmd_invite(args)
            case "clear": self.gui.clear_chat_window()
            case "mac": await self.cmd_mac(args)
            case "notice": await self.cmd_notice(args)
            case "connect":
                if len(args) != 2:
                    data = "Usage: /connect <server>\n"
                    self.add_server_message(data)
                    self.show_text(data, store=False)
                    return

                lserver_name = args[1].lower()
                await self.gui.client_connect(lserver_name)
            case "reconnect": await self.cmd_reconnect(args)
            case "disconnect":
                server = args[1] if len(args) > 1 else None
                if server:
                    await self.disconnect(server)
                else:
                    self.show_text("Please Enter a Server Name\n")
            case "detach":
                channel = args[1] if len(args) > 1 else None
                if channel and self.znc_connection:
                    await self.send_message(f"detach {channel}")
                    await self.detach_channel(channel)
                else:
                    self.show_text("You're either not connected to a ZNC or haven't provided a channel.")
            case "watch": await self.cmd_watch(args)
            case "broadcast": await self.cmd_broadcast(args)
            case "logs" | "fortunes" | "macros" | "swhois" | "sounds": self.show_file_folder(primary_command)
            case "mock": await self.cmd_mock(args)
            case None: await self.handle_user_input(user_input, timestamp)
            case _: return True
        return True

    async def send_message_chunks(self, message_chunks, channel, timestamp):
        for chunk in message_chunks:
            # Split the chunk into lines
            lines = chunk.split('\n')
            colored_sender = self.ansi_color_nickname(self.nickname)

            # Send each line separately
            for line in lines:
                if line:  # Skip empty lines
                    # Apply green text formatting here for each line
                    eline = self.replace_emojis(line)
                    styled_line = self.green_texter(eline)

                    # Send the styled line as a message, or down the DCC chat for a chat tab
                    if channel.startswith("="):
                        if not await self.send_dcc_chat_line(channel, styled_line):
                            return
                    elif not await self.send_user_message(f'PRIVMSG {channel} :{styled_line}'):
                        return

                    if self.local_echo() or channel.startswith("="):  # A DCC chat is not IRC, so nothing echoes it.
                        # Get the mode symbol for the current user
                        user_mode = self.get_user_mode(self.nickname, channel)
                        mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''
                        styled_line = self.color_message_mentions(channel, styled_line)

                        # Insert the message into the text widget
                        if self.use_time_stamp:
                            if self.echoes_here(channel):
                                self.show_text(f"{timestamp}<{mode_symbol}{colored_sender}> {styled_line}\n", store=False)
                        else:
                            if self.echoes_here(channel):
                                self.show_text(f"<{mode_symbol}{colored_sender}> {styled_line}\n", store=False)

                        # Check if it's a DM or channel
                        if any(channel.startswith(prefix) for prefix in self.chantypes):  # It's a channel
                            self.user_input_channel_message(styled_line, timestamp, mode_symbol, channel)
                        else:  # It's a DM
                            self.user_input_dm_message(styled_line, timestamp, channel)
                            await self._away_user_helper(channel)

                    # If there's only one item in the list, don't wait
                    if len(message_chunks) == 1 and len(lines) == 1:
                        return
                    else:
                        await self.pace(0.7)

    async def _away_user_helper(self, channel):
        try:
            if channel in self.away_users_dict:
                if self.away_users_dict.get(channel) == "":
                    # Run the WHOIS check since the entry is an empty string
                    await self.get_away_user_whois(channel)
                    await asyncio.sleep(0.3)

                    # Re-check the dictionary after the WHOIS call for an updated entry
                    away_message = self.away_users_dict.get(channel, "")
                    if away_message and channel not in self.away_notified:
                        self.show_text(f"User Is AWAY: {away_message}\n")
                        self.away_notified.add(channel)

                else:
                    # Directly use the existing away message
                    if channel not in self.away_notified:
                        away_message = self.away_users_dict[channel]
                        if away_message:
                            self.show_text(f"User Is AWAY: {away_message}\n")
                            self.away_notified.add(channel)
            else:
                return
        except Exception as e:
            logging.error(f"Error in _away_user_helper: {e}")

    async def _away_user_pop_out_helper(self, userchan):
        if userchan.startswith(tuple(self.chantypes)):
            return
        if self.server_name in self.gui.popped_out_channels and userchan in self.gui.popped_out_channels[self.server_name]:
            window_list = self.gui.pop_out_windows.get((self.server_name, userchan))
            window = window_list[1] if window_list else None

            if window and userchan in self.away_users_dict:
                if self.away_users_dict.get(userchan) == "":
                    await self.get_away_user_whois(userchan)
                    await asyncio.sleep(0.3)

                    away_message = self.away_users_dict.get(userchan, "")
                    if away_message and userchan not in self.away_notified:
                        window.insert_text(f"User Is AWAY: {away_message}")
                        self.away_notified.add(userchan)

                else:
                    if userchan not in self.away_notified:
                        away_message = self.away_users_dict[userchan]
                        if away_message:
                            window.insert_text(f"User Is AWAY: {away_message}")
                            self.away_notified.add(userchan)
        else:
            return

    def user_input_channel_message(self, chunk, timestamp, mode_symbol, channel):
        colored_sender = self.ansi_color_nickname(self.nickname)
        if self.server not in self.channel_messages:
            self.channel_messages[self.server] = {}
        if channel not in self.channel_messages[self.server]:
            self.channel_messages[self.server][channel] = []

        if self.use_time_stamp == True:
            self.channel_messages[self.server][channel].append(f"{timestamp}<{mode_symbol}{colored_sender}> {chunk}\n")
        elif self.use_time_stamp == False:
            self.channel_messages[self.server][channel].append(f"<{mode_symbol}{colored_sender}> {chunk}\n")

        # Log the sent message using the new logging method
        self.log_message(self.server_name, channel, self.nickname, chunk, is_sent=True)

    def is_secret_line(self, target, text):
        """True for a line that holds a password: one to a services bot or a ZNC module. Such a line is not kept
        in the history or the chat log, whether or not the server echoes it back."""
        line = f"PRIVMSG {target} :{text}"
        return self.hide_secrets(line) != line

    def user_input_dm_message(self, chunk, timestamp, channel):
        if self.is_secret_line(channel, chunk):
            return
        colored_sender = self.ansi_color_nickname(self.nickname)
        server_name = self.server
        if server_name not in self.channel_messages:
            self.channel_messages[server_name] = {}
        if channel not in self.channel_messages[server_name]:
            self.channel_messages[server_name][channel] = []
        if self.use_time_stamp == True:
            self.channel_messages[server_name][channel].append(f"{timestamp}<{colored_sender}> {chunk}\n")
        elif self.use_time_stamp == False:
            self.channel_messages[server_name][channel].append(f"<{colored_sender}> {chunk}\n")

        # Log the sent message using the new logging method
        self.log_message(self.server_name, channel, self.nickname, chunk, is_sent=True)

    def query_msg_handler(self, user, chunk, timestamp):
        if self.is_secret_line(user, chunk):
            return
        colored_sender = self.ansi_color_nickname(self.nickname)
        server_name = self.server
        if server_name not in self.channel_messages:
            self.channel_messages[server_name] = {}
        if user not in self.channel_messages[server_name]:
            self.channel_messages[server_name][user] = []
        if self.use_time_stamp == True:
            self.channel_messages[server_name][user].append(f"{timestamp}<{colored_sender}> {chunk}\n")
        elif self.use_time_stamp == False:
            self.channel_messages[server_name][user].append(f"<{colored_sender}> {chunk}\n")

        # Log the sent message using the new logging method
        self.log_message(self.server_name, user, self.nickname, chunk, is_sent=True)

    # Room kept for the green-text colour codes, which are added after the text is cut.
    GREEN_TEXT_BYTES = 4

    def text_byte_limit(self, target):
        """How many bytes of message text fit in one PRIVMSG to ``target``.

        A server relays at most 512 bytes: ":nick!user@host PRIVMSG target :text" and the CRLF. The
        user and host are our own when known, else a long guess, since they are not in the line we send.
        """
        userhost = self.known_userhost(self.nickname) or ("x" * 10, "x" * 63)
        prefix = len(f":{self.nickname}!{userhost[0]}@{userhost[1]} PRIVMSG {target} :".encode("utf-8"))
        return 512 - 2 - prefix - self.GREEN_TEXT_BYTES

    async def handle_user_input(self, user_input, timestamp):
        if not user_input:
            return
        await self.register_user_activity()

        # Escape color codes
        escaped_input = self.escape_color_codes(user_input)

        # Replace pronouns if enabled
        if self.replace_pronouns:
            processed_input = replace_pronouns(escaped_input, self.command_channel, self.pronoun_channels)
        else:
            processed_input = escaped_input

        channel = self.sendable_channel(dcc_chat=True)
        if channel:
            # Every line is cut to fit the 512 bytes a server relays, not just the first.
            limit = self.text_byte_limit(channel)
            message_chunks = []
            for line in rude_ircutil.split_input_lines(processed_input):
                if line:
                    message_chunks.extend(rude_ircutil.split_by_bytes(self.replace_emojis(line), limit))
            if not message_chunks:
                return

            # Send message chunks (green text is applied within send_message_chunks)
            await self.send_message_chunks(message_chunks, channel, timestamp)

    async def handle_pop_out_mac_command(self, args, channel):
        window_list = self.gui.pop_out_windows.get((self.server_name, channel))
        window = window_list[1] if window_list else None
        if window is None:
            return
        user_mode = self.get_user_mode(self.nickname, channel)
        mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''
        timestamp = datetime.now().strftime('[%H:%M:%S]')
        if len(args) < 2:
            available_macros = ", ".join(self.ASCII_ART_MACROS.keys())
            if window:
                window.insert_text(f"Available ASCII art macros: {available_macros}")
                window.insert_text("Usage: /mac <macro_name>")
                return

        macro_name = args[1]
        if window:
            if macro_name in self.ASCII_ART_MACROS:
                await self.register_user_activity()
                for line in self.ASCII_ART_MACROS[macro_name].splitlines():
                    formatted_message = self.format_message(line, timestamp)
                    if not await self.send_user_message(f'PRIVMSG {channel} :{formatted_message}'):
                        return
                    await self.pace(0.4)
                    if self.local_echo():
                        if self.use_time_stamp:
                            window.insert_text(f"{timestamp} <{mode_symbol}{self.nickname}> {formatted_message.strip("\n")}")
                        else:
                            window.insert_text(f"<{mode_symbol}{self.nickname}> {formatted_message.strip("\n")}")
                        await self.append_to_channel_history(channel, line, mode_symbol)
            else:
                window.insert_text(f"Unknown ASCII art macro: {macro_name}. Type '/mac' to see available macros.")

    def format_message(self, line, current_time):
        # Process the whole string and escape color codes
        processed_line = self.escape_color_codes(line)

        # Add current time and nickname to the message
        formatted_message = f'{processed_line}\n'

        return formatted_message

    def escape_color_codes(self, line):
        return escape_color_codes(line)

    async def load_ascii_art_macros(self):
        """Load ASCII art from files into a dictionary asynchronously."""
        self.show_text("\nLoading ASCII art macros...\n")
        ASCII_ART_DIRECTORY = os.path.join(G_SOURCE_DIR, 'Resources', 'Macros')

        for file in os.listdir(ASCII_ART_DIRECTORY):
            if file.endswith(".txt"):
                file_path = os.path.join(ASCII_ART_DIRECTORY, file)
                async with aiofiles.open(file_path, 'r', encoding='utf-8') as f:
                    macro_name, _ = os.path.splitext(file)
                    self.ASCII_ART_MACROS[macro_name] = await f.read()

    async def update_available_macros(self):
        """Update the available macros list."""
        self.show_text("Reloading Macros...\n")
        self.ASCII_ART_MACROS = {}
        await self.load_ascii_art_macros()
        self.show_text("Macros Reloaded!\n")
        available_macros = ", ".join(self.ASCII_ART_MACROS.keys())
        self.show_text(f"Available ASCII art macros: {available_macros}\n") 

    async def ignore_user_from_gui(self, nickname):
        try:
            if self.known_userhost(nickname) is None:
                # Nothing seen from this user yet. Ask the server, then look again.
                await self.send_who(nickname)
                await asyncio.sleep(0.5)
            userhost = self.known_userhost(nickname)
            if userhost is None:
                return
            ignore_data = f"*!{userhost[0]}@{userhost[1]}"
            if ignore_data not in self.ignore_list:
                self.ignore_list.append(ignore_data)
                await self.save_ignore_list()
                self.show_text(f"You've ignored {nickname} - {ignore_data}.\n")
            else:
                self.show_text(f"User Already In Ignore List {nickname} - {ignore_data}.\n")

        except Exception as e:
            logging.error(f"Error in ignore_user_from_gui: {e}")

    async def unignore_user_from_gui(self, nickname):
        try:
            if self.known_userhost(nickname) is None:
                await self.send_who(nickname)
                await asyncio.sleep(0.5)
            userhost = self.known_userhost(nickname)
            if userhost is None:
                return
            ignore_data = f"*!{userhost[0]}@{userhost[1]}"
            if ignore_data in self.ignore_list:
                self.ignore_list.remove(ignore_data)
                await self.save_ignore_list()
                self.show_text(f"You've unignored {nickname} - {ignore_data}.\n")
            else:
                self.show_text(f"User Not Found In Ignore List {nickname} - {ignore_data}.\n")

        except Exception as e:
            logging.error(f"Error in unignore_user_from_gui: {e}")

    def is_valid_hostmask(self, mask: str) -> bool:
            return bool(HOSTMASK_RE.match(mask))

    async def ignore_user(self, args):
        if len(args) == 1:
            ignored_users = "Ignored: " + ", ".join(self.ignore_list)
            self.show_text(f"{ignored_users}\n")
            return

        if len(args) != 2 or not self.is_valid_hostmask(args[1]):
            self.show_text("Usage: /ignore <nick!user@host>\n")
            return

        user_to_ignore = args[1]
        if user_to_ignore not in self.ignore_list:
            self.ignore_list.append(user_to_ignore)
            self.show_text(f"You've ignored {user_to_ignore}.\n")
            await self.save_ignore_list()
        else:
            self.show_text(f"{user_to_ignore} is already in your ignore list.\n")

    async def unignore_user(self, args):
        if len(args) != 2 or not self.is_valid_hostmask(args[1]):
            self.show_text("Usage: /unignore <nick!user@host>\n")
            return

        user_to_unignore = args[1]
        if user_to_unignore in self.ignore_list:
            self.ignore_list.remove(user_to_unignore)
            self.show_text(f"You've unignored {user_to_unignore}.\n")
            await self.save_ignore_list()
        else:
            self.show_text(f"{user_to_unignore} is not in your ignore list.\n")

    def list_file_key(self):
        """Name used in this server's own list files, such as <key>_ignore_list.txt."""
        return self.server_name or self.server

    def ignore_list_path(self):
        return os.path.join(G_CONFIG_DIR, f'{self.list_file_key()}_ignore_list.txt')

    async def save_ignore_list(self):
        file_path = self.ignore_list_path()

        # Saves run one at a time and swap in a complete file, so two saves can't interleave
        # and a crash can't truncate the list. The text is built now, from the list as it is now.
        content = "".join(f"{user}\n" for user in self.ignore_list)
        await write_text_atomically(file_path, content, private=True)

    async def save_dm_list(self):
        file_path = os.path.join(G_CONFIG_DIR, f'{self.server_name}_open_dms.txt')

        # open_dm and close_dm start a save each without waiting. The text is built now, from the
        # list as it is now, and the saves of this file run one at a time.
        content = "".join(f"{user}\n" for user in self.dm_list)
        await write_text_atomically(file_path, content, private=True)

    def load_ignore_list(self):
        file_path = self.ignore_list_path()
        # A server with no file yet starts from the old shared ignore_list.txt, so lists made before per-server files aren't lost.
        legacy_path = os.path.join(G_CONFIG_DIR, 'ignore_list.txt')

        source = file_path if os.path.exists(file_path) else legacy_path
        if os.path.exists(source):
            with open(source, "r", encoding='utf-8') as f:
                self.ignore_list = [line.strip() for line in f if line.strip()]
        else:
            self.ignore_list = []

        if not os.path.exists(file_path):
            with open(file_path, "w", encoding='utf-8') as f:
                for user in self.ignore_list:
                    f.write(f"{user}\n")

    def load_dm_list(self):
        # Construct the full path for the ignore_list.txt
        file_path = os.path.join(G_CONFIG_DIR, f'{self.server_name}_open_dms.txt')

        if os.path.exists(file_path):
            with open(file_path, "r", encoding='utf-8') as f:
                self.dm_list = [line.strip() for line in f.readlines()]
                for nickname in self.dm_list:
                    if nickname not in self.cap_who_for_chan:
                        self.cap_who_for_chan.append(nickname)
        else:
            # If the file doesn't exist, create it
            with open(file_path, "w", encoding='utf-8') as f:
                pass

    def reload_ignore_list(self):
        self.ignore_list = []
        self.load_ignore_list()
        self.show_text(f"Ignore List reloaded.\n")

    async def append_to_channel_history(self, channel, message, mode_symbol, is_action=False):
        timestamp = datetime.now().strftime('[%H:%M:%S] ')
        colored_sender = self.ansi_color_nickname(self.nickname)

        # Escape color codes in the message
        escaped_message = self.escape_color_codes(message)
        if self.use_time_stamp:
            formatted_message = f"{timestamp}<{mode_symbol}{colored_sender}> {escaped_message}\n"
        else:
            formatted_message = f"<{mode_symbol}{colored_sender}> {escaped_message}\n"

        # Initialize the server name
        server_name = self.server

        # Determine if it's a channel or DM
        is_channel = any(channel.startswith(prefix) for prefix in self.chantypes)
        if is_channel:  # It's a channel
            if server_name not in self.channel_messages:
                self.channel_messages[server_name] = {}
            if channel not in self.channel_messages[server_name]:
                self.channel_messages[server_name][channel] = []
            self.channel_messages[server_name][channel].append(formatted_message)
        else:  # It's a DM
            if server_name not in self.channel_messages:
                self.channel_messages[server_name] = {}
            if channel not in self.channel_messages[server_name]:
                self.channel_messages[server_name][channel] = []
            self.channel_messages[server_name][channel].append(formatted_message)

    def cowsay(self, message):
        """Formats the given message in a 'cowsay' format."""
        def random_color():
            """Returns a random IRC color code."""
            return f'\x03{random.randint(2, 15):02d}'

        # Find the longest line in the input message to determine the maximum width.
        max_line_length = max(len(line) for line in message.split('\n'))
        # Adjust for the added spaces and border characters
        # 2 for initial and end space + 2 for border characters. A short message keeps a usable width,
        # because textwrap refuses a width of 0 or less.
        adjusted_width = max(max_line_length - 4, min(max_line_length, 10), 1)

        # Manually split lines to check for one-word lines.
        raw_lines = message.split('\n')
        wrapped_lines = []
        for line in raw_lines:
            if len(line.split()) == 1:  # Single word line
                wrapped_lines.append(line)
            else:
                wrapped_lines.extend(textwrap.wrap(line, adjusted_width) or [""])  # A blank line stays a blank line.

        # Format lines using cowsay style.
        if len(wrapped_lines) == 1:
            # Special case: single line message.
            combined_message = f"/ {wrapped_lines[0].ljust(adjusted_width)} \\"
        else:
            lines = [f"/ {wrapped_lines[0].ljust(adjusted_width)} \\"]
            for line in wrapped_lines[1:-1]:
                lines.append(f"| {line.ljust(adjusted_width)} |")
            lines.append(f"\\ {wrapped_lines[-1].ljust(adjusted_width)} /")
            combined_message = '\n'.join(lines)

        # Find the longest line again (after formatting) to adjust the borders accordingly.
        max_line_length = max(len(line) for line in combined_message.split('\n'))

        top_border = ' ' + '_' * (max_line_length - 2)

        # Set the bottom border to match the max line length
        bottom_border = ' ' + '-' * (max_line_length - 2)

        cow = """
       \\   ^__^
        \\  (oo)\\_______
           (__)\\       )\\/\\
               ||----w |
               ||     ||"""

        # Apply random colors
        top_border_colored = random_color() + top_border + '\x0F'
        bottom_border_colored = random_color() + bottom_border + '\x0F'
        combined_message_colored = '\n'.join([random_color() + line + '\x0F' for line in combined_message.split('\n')])

        return f"{top_border_colored}\n{combined_message_colored}\n{bottom_border_colored}{cow}"

    def wrap_text(self, text, width=100):
        """Dont spam that channel"""
        return textwrap.fill(text, width)

    FORTUNE_DIRECTORY = os.path.join(G_SOURCE_DIR, "Resources", "Fortunes")

    def fortune_lists(self):
        """The names of the fortune lists, which are the .txt files in the Fortunes folder, without the extension."""
        try:
            return sorted(f[:-4] for f in os.listdir(self.FORTUNE_DIRECTORY) if f.endswith('.txt'))
        except OSError:
            return []

    def fortune_match(self, name):
        """The fortune list a typed name means, or None.

        The name is compared with the files that exist, so it can never point anywhere else: ``../x``
        or an absolute path matches nothing. The case of the name doesn't matter.
        """
        wanted = (name or "").lower()
        return next((listed for listed in self.fortune_lists() if listed.lower() == wanted), None)

    def get_fortune_file(self, file_name=None):
        """The path of the named fortune list, or of a random one when no name is given. None if there is none."""
        if file_name:
            listed = self.fortune_match(file_name)
            return os.path.join(self.FORTUNE_DIRECTORY, listed + ".txt") if listed else None
        lists = self.fortune_lists()
        return os.path.join(self.FORTUNE_DIRECTORY, random.choice(lists) + ".txt") if lists else None

    def pick_fortune(self, file_name=None):
        """One random entry of a fortune list, as ``(text, None)``, or ``(None, reason)`` when there isn't one."""
        path = self.get_fortune_file(file_name)
        if path is None:
            lists = self.fortune_lists()
            if file_name:
                shown = file_name if len(file_name) <= 40 else file_name[:40] + "..."
                return None, f"There is no fortune list named '{shown}'. Lists: {', '.join(lists) or 'none'}"
            return None, "There are no fortune lists."
        try:
            with open(path, 'r', encoding='utf-8') as f:
                entries = [entry.strip() for entry in f.read().split('%') if entry.strip()]
        except (OSError, UnicodeDecodeError) as e:
            return None, f"Could not read the fortune list {os.path.basename(path)}: {e}"
        if not entries:
            return None, f"The fortune list {os.path.basename(path)} is empty."
        return random.choice(entries), None

    async def fortune_cowsay(self, mode_symbol, file_name=None):
        colored_sender = self.ansi_color_nickname(self.nickname)
        timestamp = datetime.now().strftime('[%H:%M:%S] ')
        selected_channel = self.sendable_channel()
        if selected_channel is None:
            return

        chosen_fortune, problem = self.pick_fortune(file_name)
        if problem:
            self.show_text(f"{problem}\n")
            return

        wrapped_fortune_text = self.wrap_text(chosen_fortune)
        cowsay_fortune = self.cowsay(wrapped_fortune_text)

        for line in cowsay_fortune.split('\n'):
            if self.use_time_stamp == True:
                formatted_message = f"{timestamp}<{mode_symbol}{colored_sender}> {line}\n"
            elif self.use_time_stamp == False:
                formatted_message = f"<{mode_symbol}{colored_sender}> {line}\n"
            if not await self.send_user_message(f'PRIVMSG {selected_channel} :{line}'):
                return
            await self.pace(0.4)
            if self.local_echo():
                await self.append_to_channel_history(selected_channel, line, mode_symbol)
                if self.echoes_here(selected_channel):
                    self.show_text(formatted_message, store=False)

    async def cowsay_custom_message(self, message, mode_symbol):
        """Wrap a custom message using the cowsay format."""
        colored_sender = self.ansi_color_nickname(self.nickname)
        timestamp = datetime.now().strftime('[%H:%M:%S] ')
        selected_channel = self.sendable_channel()
        if selected_channel is None:
            return
        wrapped_message = self.wrap_text(message)
        cowsay_output = self.cowsay(wrapped_message)

        for line in cowsay_output.split('\n'):
            if self.use_time_stamp == True:
                formatted_message = f"{timestamp}<{mode_symbol}{colored_sender}> {line}\n"
            elif self.use_time_stamp == False:
                formatted_message = f"<{mode_symbol}{colored_sender}> {line}\n"
            if not await self.send_user_message(f'PRIVMSG {selected_channel} :{line}'):
                return
            await self.pace(0.4)
            if self.local_echo():
                await self.append_to_channel_history(selected_channel, line, mode_symbol)
                if self.echoes_here(selected_channel):
                    self.show_text(formatted_message, store=False)

    async def send_ctcp_request(self, target_nick, ctcp_command):
        """Sends a CTCP request to a target."""
        ctcp_message = f"\x01{ctcp_command.upper()}\x01"
        await self.send_message(f'PRIVMSG {target_nick} :{ctcp_message}')

    async def cmd_mode(self, args):
        """/mode [target] [modes [parameters...]]. With no modes it asks the server for the current ones.

            A first argument that starts with + or - is a mode string for the channel on screen.
        """
        if args and args[0][:1] in ('+', '-'):
            target, modes, params = self.command_channel, args[0], args[1:]
            if not self.is_channel(target):
                self.show_text("Usage: /mode [channel] [+|-]<flags> [parameters...]. Select a channel, or name one.\n")
                return
        elif args:
            target, modes, params = args[0], (args[1] if len(args) > 1 else None), args[2:]
        else:
            target, modes, params = self.command_channel, None, []
            if not self.is_channel(target):
                self.show_text("Usage: /mode [channel] [+|-]<flags> [parameters...]. Select a channel, or name one.\n")
                return
        await self.set_mode(target, modes, params)

    def mode_parameters_needed(self, modes):
        """How many parameters a channel mode string must carry, from the server's CHANMODES and PREFIX.

            Status modes (such as o and v) always need a nickname. A key needs its parameter when set,
            and a limit-style mode (type C) only when set. A list mode (such as b) needs none, because
            giving none asks the server for the list. Letters the client doesn't know need none.
        """
        needed = 0
        adding = True
        for char in modes:
            if char == '+':
                adding = True
            elif char == '-':
                adding = False
            elif char in self.mode_to_symbol:
                needed += 1
            elif adding and (char in self.chanmodes.get('parameter', []) or char in self.chanmodes.get('setting', [])):
                needed += 1
        return needed

    async def set_mode(self, target, modes=None, params=()):
        """Send ``MODE <target> [modes [parameters]]``.

            With no modes it asks for the current ones. A channel mode string that is missing
            parameters is refused here, with a message, instead of being sent half-formed.
        """
        if not modes:
            await self.send_message(f'MODE {target}')
            return
        params = list(params)
        if self.is_channel(target):
            needed = self.mode_parameters_needed(modes)
            if len(params) < needed:
                self.show_text(f"/mode {modes} needs {needed} parameter{'s' if needed != 1 else ''} and got {len(params)}. "
                               f"Example: /mode {target} +o nickname\n")
                return
        await self.send_message(' '.join(['MODE', target, modes, *params]))

    async def request_send_topic(self, new_topic=None):
        channel = self.command_channel
        if channel:
            if new_topic:
                # Set the new topic
                await self.send_message(f'TOPIC {channel} :{new_topic}')
            else:
                # Request the current topic
                await self.send_message(f'TOPIC {channel}')
        else:
            self.show_text("No channel selected. Use /join to join a channel.\n", store=False)

    async def refresh_user_list_for_current_channel(self):
        channel = self.command_channel
        if _pop_out_context.get() is None:
            self.gui.clear_user_list()
        if channel:
            await self.send_message(f'NAMES {channel}')
        else:
            self.show_text("No channel selected. Use /join to join a channel.\n", store=False)

    async def change_nickname(self, new_nick, is_from_token=False):
        if not is_from_token:
            # The server decides. The NICK it sends back reaches prtcl_NICK, which applies the change.
            # A rejected nick (432, 433, 436, 437, 438, 447, 484 and so on) leaves the old one in place.
            await self.send_message(f'NICK {new_nick}')
            return
        self.nickname = new_nick  # update local state
        self.gui.update_nick_channel_label()

    async def ping_server(self):
        # Initialize ping_start_time to the current time
        self.ping_start_time = time.time()

        await self.send_message(f'PING {self.server}')

    async def ping_user(self, user):
        """CTCP PING a user. The reply is timed by ``handle_ctcp_reply``. ping_start_time belongs to the server's PING."""
        now = time.time()
        self.ctcp_pings = {nick: sent for nick, sent in self.ctcp_pings.items() if now - sent[1] < 120}
        token = f"{now:.3f}"
        self.ctcp_pings[self.casefold(user)] = (token, now)
        await self.send_message(f"PRIVMSG {user} :\x01PING {token}\x01")

    def handle_ctcp_reply(self, nick, message):
        """Show a CTCP reply that came in a NOTICE, and time it if it answers our /ping. Returns the text shown."""
        body = message.strip("\x01")
        command, _, rest = body.partition(" ")
        command = command.upper()
        if command == "DCC":
            self.dcc_notice(nick, rest)
        sent = self.ctcp_pings.get(self.casefold(nick)) if command == "PING" else None
        if sent and rest.strip() == sent[0]:
            del self.ctcp_pings[self.casefold(nick)]
            text = f"Ping reply from {nick}: {(time.time() - sent[1]) * 1000:.0f}ms\n"
        else:
            text = f"CTCP {command} reply from {nick}: {rest}\n" if rest else f"CTCP {command} reply from {nick}\n"
        return text

    def help_categories(self):
        """The /help text, by category. Every command in _run_command needs a line here, and a test checks it."""
        categories = {
            "Channel Management": [
                "Use Your Right Click for Config and more.",
                "/join <channel> [key] - Joins a channel, with its key if it has one",
                "/part <channel> [reason] - Leaves a channel",
                "/sw <channel> - Returns a popped-out channel to the main window",
                "/list - Requests the channel list and opens the channel list window",
                "/topic [new topic] - Requests the topic for the current channel, or sets it if you give one",
                "/names - Refreshes the user list for the current channel",
                "/banlist - Shows ban list for channel",
                "/invitelist [channel] - Shows the invite exception list (+I) for a channel",
                "/exceptlist [channel] - Shows the ban exception list (+e) for a channel",
                "/quietlist [channel] - Shows the quiet list (+q) for a channel",
                "/invite <user> <channel> - invites a user to a channel",
                "/kick <user> <channel> [message]",
                "/op, /deop, /voice, /devoice [channel] <nick> [nick...] - Gives or takes channel operator or voice status",
                "/ban, /unban [channel] <nick or mask> [...] - Bans or unbans a host. A nickname becomes *!*@host when its host is known",
                "/kickban <nick> [channel] [reason] - Bans a user's host, then kicks them",
                "/knock <channel> [message] - Asks to be invited to an invite-only channel",
                "/search [-a] <text> - Searches this channel's history and shows the matches in the !SEARCH! tab. -a searches every channel on the server",
                "/mentions - Shows all mentions of your nickname. /mentions clear clears them.",
                "/watch Example /watch [+/-]: /watch +exampleuser or /watch -exampleuser",
                "/logs - Shows the channel logs folder",
                "/swhois - shows the whois logs collected from DMs if auto whois is turned on or if you've whois'd a user",
                "_________",
            ],
            "String Formatting": [
                "To use formatting use the format control characters as follows",
                "\\x02 - Bold",
                "\\x1D - Italic",
                "\\x1F - Underline",
                "\\x1E - Strike-Through",
                "\\x03<colorcode> - Color",
                "\\x0F - Terminate formatting - end of format string",
                "\\x16 - Inverse control character. Swaps the color",
                "Example: \\x0304example text\\x0F",
                "When using the GUI for format select first the type of format example: bold. Then select the color.",
                "_________",
            ],
            "Private Messaging": [
                "/query <nickname> [message] - Opens a DM with a user, and sends the message if you give one",
                "/cq <nickname> - Closes a DM with a user",
                "/msg <nickname> [message] - Sends a private message to a user",
                "/dcc send <nick> <file> - Offers a file straight to a user (DCC). They must accept it",
                "/dcc chat <nick> - Starts a direct chat in a =nick tab, or accepts one they offered",
                "/dcc list - Shows DCC transfers and the offers waiting for you",
                "/dcc accept [number] - Takes a file or chat offer. /dcc reject [number] declines it",
                "/dcc accept all [nick] - Takes every waiting file offer. /dcc auto <nick> takes all of a user's files from now on (/dcc auto <nick> off stops)",
                "/dcc cancel <number> - Stops a transfer. /dcc close <nick> ends a chat",
                "/dcc clear - Removes finished transfers from the list. /dcc folder shows where downloads go",
                "_________",
            ],
            "User Commands": [
                "/nick <new nickname> - Changes the user's nickname",
                "/away [message] - Sets the user as away",
                "/back - Removes the 'away' status",
                "/who [channel or mask] - Lists users in a channel or matching a mask",
                "/ignore - Shows your ignore list. /ignore <nick!user@host> adds a mask to it",
                "/unignore <nick!user@host> - Removes a mask from your ignore list",
                "/whois <nickname> - Shows information about a user",
                "/me <action text> - Sends an action to the current channel",
                "/clear - clears the chat window and removes all messages for the current channel",
                "_________",
            ],
            "Server Interaction": [
                "/ping [user] - Pings the currently selected server, if user is specified it will ping that user.",
                "/time - Asks the server for its time",
                "/motd, /admin, /info, /version [server] - Shows the server's message of the day, admin details, info or version",
                "/lusers - Shows how many users and servers the network has",
                "/stats <letter> [server] - Asks the server for statistics, for example /stats u for its uptime",
                "/oper <name> <password> - Logs in as an IRC operator",
                "/cancel - Stops the lines that are still waiting to be sent, such as the rest of a large paste",
                "/caps [name] - Shows which IRCv3 capabilities the server offers and which are enabled, or the state of one, for example /caps echo-message",
                "/saslkey [new <file>] - Shows the public key for SASL ECDSA-NIST256P-CHALLENGE, or makes a new key file",
                "/quote <IRC command> - Sends raw IRC message to the server",
                "/CTCP <nickname> <command> - Sends a CTCP request",
                "/mode [channel] [+|-]<flags> [parameters...] - Sets modes, for example /mode #channel +o nickname or /mode +ov nick1 nick2. /mode [channel] alone shows the current modes",
                "_________",
            ],
            "Broadcasting": [
                "/notice <target> [message] - Sends notice to target or channel.",
                "/broadcast #channel,#channel,#channel <message> - Sents message to all listed channels.",
                "_________",
            ],
            "Help and Connection": [
                "/quit [message] - Closes connection and client, with an optional quit message",
                "/help - Redisplays this message",
                "/disconnect - Will disconnect you from the given server name",
                "/reconnect [server] - Disconnects and connects again, reading the server's settings file afresh (address, SSL, certificates, proxy and login changes apply)",
                "/connect <server_name> - Will connect you to the given server",
                "_________",
            ],
            "ZNC Commands": [
                "/detach - Detaches you from the given channel Example: /detach #channel",
                "_________",
            ],
            "Key Bindings": [
                *shortcuts.help_lines(getattr(self.gui, "shortcut_keys", None)),
                "_________",
            ],
            "Fun": [
                "/cowsay: Built in, /cowsay <text> | /cowsay <fortune list>",
                "/fortune: Built in, /fortune <fortune list>",
                "/mac <macro> - sends a chosen macro to a channel /mac - shows available macros",
                "/macros - Shows the macros folder",
                "/fortunes - Shows the fortunes folder",
                "/sounds - Shows custom ping sound folder",
                "/mock <string> - uses mocking such as: tHiS Is a StRiNg.",
                "Macros: To add a macro, save a .txt file with your chosen macro and add it to the Art folder within your installation directory.",
                "Fortune Lists: dadjoke(jokes your dad makes), yomama(YO MAMA SO FAT), therules(Ferengi Rules of Acquisition)",
                "Add your own fortune lists to the Fortune List folder within your installation directory.",
                "_________",
            ],
            "Extra Info": [
                "Please see https://github.com/ShrugShoulders/RudeChat for more information on RudeChat configuration.",
            ],
        }
        return categories

    def display_help(self):
        categories = self.help_categories()

        try:
            help_channel = f"!HELP!"
            self.remove_help_info()
            if help_channel not in self.joined_channels:
                self.joined_channels.append(help_channel)
                if help_channel not in self.cap_who_for_chan:
                    self.cap_who_for_chan.append(help_channel)
                self.update_gui_channel_list()
                self.gui.update_channel_label()

                # Add help data to the channel history
                help_lines = self.history_for(help_channel)
                for category, commands in categories.items():
                    help_lines.append(f"{category}:\n")
                    for cmd in commands:
                        help_lines.append(f"{cmd}\n")

                self.gui.channel_topics[self.server_name][help_channel] = "HELP"

            # Update the GUI
            self.gui.insert_and_scroll()
        except Exception as e:
            logging.error(f"Exception in help: {e}")

    def set_gui(self, gui):
        self.gui = gui

    def set_server_name(self, server_name):
        self.server_name = server_name
        self.gui.update_nick_channel_label()

    def display_server_motd(self, server_name=None):
        if server_name:
            messages = self.motd_dict.get(server_name, f"You're not connected to: {self.server_name}")
            self.gui.insert_text_widget(f"{messages}\n")

    def show_upload_error(self, message):
        """Show an upload error without a nested Qt loop, so the asyncio loop keeps running."""
        box = QMessageBox(QMessageBox.Icon.Warning, "Upload Error", message, parent=self.gui)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def post_json_through_proxy(self, url, payload):
        """POST JSON over the proxy. Returns (status, decoded body). Blocking."""
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        secure = parts.scheme == 'https'
        timeout = max(self.UPLOAD_TIMEOUT)
        port = parts.port or (443 if secure else 80)
        sock = connect_through_proxy(
            self.proxy_type, self.proxy_host, self.proxy_port, host, port,
            self.proxy_username, self.proxy_password, timeout)
        try:
            if secure:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            connection = http.client.HTTPSConnection(host, port, timeout=timeout) if secure \
                else http.client.HTTPConnection(host, port, timeout=timeout)
            connection.sock = sock
            path = parts.path or '/'
            if parts.query:
                path += '?' + parts.query
            connection.request('POST', path, body=json.dumps(payload),
                               headers={'Content-Type': 'application/json'})
            response = connection.getresponse()
            return response.status, json.loads(response.read().decode('utf-8'))
        finally:
            sock.close()

    def upload_paste(self, filename):
        """Read the file and post it to the paste service. Blocking: run it in a worker thread.

        Returns the paste link. Raises UploadError with a message fit to show the user.
        """
        try:
            with open(filename, 'rb') as f:
                raw = f.read()
        except FileNotFoundError:
            raise UploadError("File not found.")
        except OSError as e:
            raise UploadError(f"Error checking file content or extension: {e}")

        try:
            content = raw.decode('utf-8')
        except UnicodeDecodeError:
            raise UploadError("Not a supported filetype.")

        payload = {"expiry": "1day", "files": [{"lexer": "autodetect", "content": content}]}
        try:
            if self.proxy_type == PROXY_NONE:
                outcome = requests.post(url=self.UPLOAD_URL, json=payload, timeout=self.UPLOAD_TIMEOUT)
                status, body = outcome.status_code, outcome.json()
            else:
                status, body = self.post_json_through_proxy(self.UPLOAD_URL, payload)
            if status == 200:
                return body["link"]
            raise UploadError(str(body.get("message", "Unknown Error")))
        except UploadError:
            raise
        except (requests.exceptions.RequestException, OSError) as e:
            raise UploadError(f"Network error during upload: {e}")
        except KeyError:
            raise UploadError("Error parsing server response.")
        except Exception as e:
            raise UploadError(f"An unexpected error occured: {e}")

    async def handle_upload(self, filename):
        """Upload the chosen file and post the link. The file dialog is opened by the caller, not here."""
        try:
            link = await asyncio.to_thread(self.upload_paste, filename)
        except UploadError as e:
            self.show_upload_error(str(e))
            return
        await self.command_parser("RudeChat Upload: " + link)

    # Combined Handlers
    def bprtcl_to_client(self, tokens):
        data = ""

        try:
            match tokens.command:
                case "ERROR": data = f"ERROR: {' '.join(tokens.params) if tokens.params else 'Unknown error'}\n"
                case "250": data = f"Server Info: {tokens.params[-1]}\n"
                case "266": data = f"Server Users Info: {tokens.params[-1]}\n"
                case "305":
                    self.away_users_dict.pop(self.nickname, None)
                    self.gui.highlight_away_users()
                    self.gui.update_users_label()
                    data = f"{self.server_name}: You are no longer marked as being away\n"
                case "306":
                    self.away_users_dict.setdefault(self.nickname, "Away")
                    self.gui.highlight_away_users()
                    self.gui.update_users_label()
                    data = f"{self.server_name}: You have been marked as being away\n"
                case "346": data = self.format_list_entry("Invite mask", tokens.params[1:])
                case "347": data = f"End of invite list for channel: {tokens.params[1]}\n"
                case "348": data = self.format_list_entry("Exception mask", tokens.params[1:])
                case "349": data = f"End of exception list for channel: {tokens.params[1]}\n"
                case "367": data = self.format_list_entry("Banmask", tokens.params[1:])
                case "368": data = f"End of ban list for channel: {tokens.params[1]}\n"
                case "728": data = self.format_list_entry("Quiet mask", tokens.params[1:])
                case "729": data = f"End of quiet list for channel: {tokens.params[1]}\n"
                case "381": data = f"{self.server_name}: {tokens.params[-1]}\n"
                case "391":
                    # <client> <server> :<time string>. Some servers leave out the server name.
                    server_name = tokens.params[1] if len(tokens.params) > 2 else tokens.source
                    data = f"Server Time from {server_name}: {tokens.params[-1]}\n"
                case "431": data = f"{tokens.source} {" ".join(tokens.params)}\n"
                case "461": data = f"{tokens.source} {" ".join(tokens.params)}\n"
                case "477": data = f"Cannot join channel {tokens.params[1]}: {tokens.params[2]}\n"

            # Ban list lines name their channel. A popped-out channel shows them in its own window.
            window = self.pop_out_window(tokens.params[1]) if tokens.command in ("346", "347", "348", "349", "367", "368", "728", "729") else None
            if window is not None:
                window.insert_text(data.rstrip("\n"))
            else:
                self.show_text(data)
        except Exception as e:
            logging.error(f"Error in bprtcl_to_client ({tokens.command}): {e}")

    async def bprtcl_to_server(self, tokens):
        data = ""

        try:
            match tokens.command:
                case "KILL": data = f"{tokens.source} {tokens.params[0]}: {tokens.params[1]}\n"
                case "WALLOPS": data = f"{tokens.source}: {tokens.params[0]}\n"
                case "263":
                    if self.send_limiter.slow_down():
                        self.show_text(f"The server asked us to slow down, so lines go out more slowly for a while.\n")
                    source = tokens.source
                    param_len = len(tokens.params)

                    if param_len == 3:
                        issued_command = tokens.params[1]
                        message = tokens.params[2]
                        data = f"{source}: {issued_command} - {message}\n"
                    elif param_len == 2:
                        issued_command = tokens.params[0]
                        message = tokens.params[1]
                        data = f"{source}: {issued_command} - {message}\n"
                    else:
                        data = f"{source}: Unexpected parameter count ({param_len})\n"
                case "307": data = f"{tokens.source} {tokens.params[0]} {tokens.params[1]}: {tokens.params[2]}\n"
                case "324": data = f"Modes for {tokens.params[1]}: {tokens.params[2]}\n"
                case "328": data = f"URL for {tokens.params[1]} {tokens.params[2]}\n"
                case "329": data = f"Creation time for {tokens.params[1]}: {datetime.fromtimestamp(int(tokens.params[2]), tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
                case "341": data = f"{tokens.source} {' '.join(tokens.params)}\n"
                case "378": data = f"{tokens.source} {tokens.params[0]} {tokens.params[1]}: {tokens.params[2]}\n"
                case "379": data = f"{tokens.source} {tokens.params[0]}: {tokens.params[1]} {tokens.params[2]}\n"
                case "396": data = f"Your host is now hidden as: {tokens.params[1]}. Reason: {tokens.params[2]}\n"
                case "403": data = f"{tokens.params[2]}: {tokens.params[1]}\n"
                case "404": data = f"{tokens.params[1]}: {tokens.params[2]}"
                case "432": data = f"{tokens.source} {tokens.params[0]}: {f"""{tokens.params[2]}"""}\n"
                case "442": data = f"{tokens.params[1]}: {tokens.params[2]}\n"
                case "443": data = f"{tokens.params[2]}: {tokens.params[3]}\n"
                case "464": data = f"{tokens.source} {tokens.params[0]} {tokens.params[1]}\n"
                case "472": data = f"Unknown mode for {tokens.params[1]}: {tokens.params[2]}\n"
                case "482": data = f"{tokens.params[1]}: {tokens.params[2]}\n"
                case "487": data = f"{tokens.source} {tokens.params[0]}: {f"""{tokens.params[1]}"""}\n"
                case "716": data = f"{tokens.source}: {tokens.params[1]} {tokens.params[2]}\n"
                case "900": data = f"Successfully authenticated as: {tokens.params[3]}\n"

            self.add_server_message(data)
            if tokens.command in ("464", "482"):  # A refused OPER, or a command that needs channel operator status.
                self.show_text(data, store=False)
        except Exception as e:
            logging.error(f"Error in bprtcl_to_server ({tokens.command}): {e}")

    def bprtcl_topic(self, tokens):
        """Handle viewing/changing channel topics"""
        channel_name = tokens.params[1]
        try:
            match tokens.command:
                case "331":
                    # RPL_NOTOPIC (numeric 331) - The channel has no topic. Drop any older one.
                    self.gui.channel_topics.setdefault(self.server_name, {})[channel_name] = ""
                    window = self.pop_out_window(channel_name)
                    if window is not None:
                        window.insert_text("No topic is set")
                    elif channel_name == self.current_channel and self.is_displayed():
                        self.gui.topic_label.setText("Topic: ")
                        self.show_text("No topic is set\n", store=False)
                case "332":
                    # RPL_TOPIC (numeric 332) - Topic for the channel is being sent
                    topic = tokens.params[2]
                    # Check if the server entry exists in the dictionary
                    if self.server_name not in self.gui.channel_topics:
                        self.gui.channel_topics[self.server_name] = {}
                    # Set the topic for the channel under the server entry
                    self.gui.channel_topics[self.server_name][channel_name] = topic
                    window = self.pop_out_window(channel_name)
                    if window is not None:
                        window.insert_text(f"Topic: {topic}")
                    elif channel_name == self.current_channel and self.is_displayed():
                        self.gui.topic_label.setText(f"Topic: {topic}")
                        self.show_text(f"Topic: {topic}\n", store=False)
                case "333":
                    # RPL_TOPICWHOTIME (numeric 333) - Who set the topic and when
                    who_set = tokens.params[2]
                    window = self.pop_out_window(channel_name)
                    if window is not None:
                        window.insert_text(f"Topic Set By: {who_set}")
                    elif channel_name == self.current_channel:
                        self.show_text(f"Topic Set By: {who_set}\n", store=False)
                case "TOPIC":
                    # TOPIC command is received indicating a change in topic
                    channel_name = tokens.params[0]
                    topic = tokens.params[1]
                    message = f"Topic has been changed to: {topic}\n"

                    # Check if the server entry exists in the dictionary
                    if self.server_name not in self.gui.channel_topics:
                        self.gui.channel_topics[self.server_name] = {}
                    self.gui.channel_topics[self.server_name][channel_name] = topic

                    # Add TOPIC CHANGED message to channel history & Display message 
                    if self.server not in self.channel_messages:
                        self.channel_messages[self.server] = {}
                    if channel_name not in self.channel_messages[self.server]:
                        self.channel_messages[self.server][channel_name] = []

                    self.channel_messages[self.server][channel_name].append(message)

                    # Set the topic for the channel under the server entry
                    if channel_name == self.current_channel and self.gui.irc_client == self:
                        self.gui.topic_label.setText(f"Topic: {topic}")
                        self.show_text(f"Topic: {message}", store=False)
        except Exception as e:
            logging.error(f"Error in bprtcl_topic ({tokens.command}): {e}")

    NO_MODES_TEXT = "No Modes"

    @classmethod
    def merge_who_modes(cls, current, channel, modes):
        """Update the User Data "mode" text, "#a(@), #b(+)", with what WHO just said about ``channel``.

        A channel appears once, with its latest status. A user with no status there has no entry, and
        a user with no status anywhere reads "No Modes".
        """
        entries = {}
        for item in current.split(", "):
            name, bracket, rest = item.rpartition("(")
            if bracket and rest.endswith(")") and name:
                entries[name] = rest[:-1]
        if modes:
            entries[channel] = modes
        else:
            entries.pop(channel, None)
        return ", ".join(f"{name}({status})" for name, status in entries.items()) or cls.NO_MODES_TEXT

    async def bprtcl_who_replies(self, tokens):
        if self.log_on:
            logging.debug(f"WHO Tokens: {tokens}")
        if not hasattr(self, 'who_details'):
            self.who_details = []

        # Helper method to compile WHO data.
        def update_user_data(nickname, new_data):
            # Check if the user already exists in who_user_data
            if nickname in self.who_user_data:
                user_data = self.who_user_data[nickname]

                # Update the "shared-channels"
                if "channel" in new_data:
                    # Ensure "shared-channels" is a string
                    if "shared-channels" not in user_data:
                        user_data["shared-channels"] = user_data.get("channel", new_data["channel"])
                    elif new_data["channel"] not in user_data["shared-channels"].split(", "):
                        # Append the new channel to the string if it's not already included
                        user_data["shared-channels"] += f", {new_data['channel']}"

                # Update other fields in user_data
                for key, value in new_data.items():
                    if key not in {"shared-channels", "mode"} and (key not in user_data or user_data[key] != value):
                        user_data[key] = value

                # Update the "mode" field: one entry per channel, replaced when the user's status there changes.
                if "mode" in new_data and "channel" in new_data:
                    user_data["mode"] = self.merge_who_modes(user_data.get("mode", ""), new_data["channel"], new_data["mode"])

            else:
                # Initialize new user data with "shared-channels" and "mode" as strings
                new_data["shared-channels"] = new_data.get("channel", "")
                new_data["mode"] = self.merge_who_modes("", new_data["channel"], new_data["mode"]) if "mode" in new_data else ""
                self.who_user_data[nickname] = new_data

        try:
            if (tokens.command == "315"):
                messages = []
                for details in self.who_details:
                    message = f"User {details['nickname']} ({details['username']}@{details['host']}) on {details['server']} in {details['channel']} - Status: {details['status']} ({details['mode']}) {details['who_message']}"
                    messages.append(message)
                final_message = "\n".join(messages)
                if self.who_user_request:
                    self.show_text(f"{final_message}\n")
                    self.who_user_request = False

                # Reset the who_details for future use
                self.who_details = []
            else:
                channel = tokens.params[1]
                username = tokens.params[2]
                host = tokens.params[3]
                server = tokens.params[4]
                nickname = tokens.params[5]
                status = tokens.params[6]
                mode_state = status[1:] if len(status) > 1 else ""
                account = ""
                who_message = ""

                # Determine if the user is away
                away_status = "Away" if status.startswith('G') else "Active"
                self._who_reply_data_handler(away_status, nickname)

                user_details = {}

                match tokens.command:
                    case "352":
                        who_message = tokens.params[7]

                        user_details = {
                            "nickname": nickname,
                            "username": username,
                            "host": host,
                            "server": server,
                            "channel": channel,
                            "status": away_status,
                            "mode": mode_state,
                            "who_message": who_message
                        }
                    case "354":
                        account = tokens.params[8]
                        if account in self.NO_ACCOUNT:
                            account = ""  # Not logged in. Don't show 0 as an account name.
                        who_message = tokens.params[9]

                        user_details = {
                            "nickname": nickname,
                            "username": username,
                            "host": host,
                            "server": server,
                            "channel": channel,
                            "status": away_status,
                            "mode": mode_state,
                            "account": account,
                            "who_message": who_message
                        }

                update_user_data(nickname, user_details)
                self.who_details.append(user_details)

                if (tokens.command == "354"): self.cache_accountname(nickname, account)
        except Exception as e:
            logging.error(f"Error in bprtcl_who_replies ({tokens.command}): {e}")

    WHOIS_FIELDS = {
        "301": "Away", "312": "Server", "313": "Operator", "317": "Idle Time", "319": "Channels",
        "330": "Logged In As", "338": "Actual IP", "671": "Secure Connection", "275": "Secure Connection",
        "276": "Certificate Fingerprint", "310": "Helper", "320": "Note", "335": "Bot",
    }

    async def bprtcl_whois_replies(self, tokens):
        try:
            nickname = tokens.params[1]
            info = tokens.params[2]
            match tokens.command:
                case "311":
                    self.whois_data[nickname] = {"Username": info, "Hostname": tokens.params[3], "Realname": tokens.params[5]}
                case "318":
                    record = self.whois_data.get(nickname)
                    wanted = self.whois_user_request
                    self.whois_user_request = False
                    # A 401 comes first for a missing nick, and a 301 alone can leave a partial record.
                    if wanted and record and "Username" in record:
                        whois_response = f"WHOIS for {nickname}:\n"
                        for key, value in record.items():
                            whois_response += f"{key}: {value}\n"

                        # Generate and append the /ignore suggestion
                        ignore_suggestion = f"*!{record['Username']}@{record['Hostname']}"
                        whois_response += f"\nSuggested /ignore mask: {ignore_suggestion}\n"

                        self.whois_display(whois_response)
                        await self.save_whois_to_file(nickname)
                case _:
                    field = self.WHOIS_FIELDS.get(tokens.command)
                    if field is None:
                        return
                    # Some servers send 301 or 330 before 311, so those two start a record.
                    if tokens.command in ("301", "330"):
                        record = self.whois_data.setdefault(nickname, {})
                    else:
                        record = self.whois_data.get(nickname)
                    if record is None:
                        return
                    if tokens.command == "317":
                        info = str(timedelta(seconds=int(info)))
                    record[field] = info
                    if tokens.command == "301" and nickname in self.away_users_dict:
                        self.away_users_dict[nickname] = info

        except Exception as e:
            logging.error(f"Error in bprtcl_whois_replies ({tokens.command}): {e}")

    @staticmethod
    def format_list_entry(label, params):
        """Text for one entry of a ban, invite, exception or quiet list.

        ``params`` start at the channel. The quiet list (728) adds the mode letter before the mask.
        """
        channel, rest = params[0], params[1:]
        if rest and len(rest[0]) == 1 and rest[0].isalpha():
            rest = rest[1:]
        mask = rest[0] if rest else ""
        setter = rest[1] if len(rest) > 1 else "unknown"
        when = rude_ircutil.format_timestamp(rest[2]) if len(rest) > 2 else "unknown"
        return f"Channel: {channel}, {label}: {mask}, Set by: {setter}, Timestamp: {when}\n"

    def prtcl_standard_reply(self, tokens):
        """FAIL and WARN go to the chat and the server tab. NOTE goes to the server tab only."""
        try:
            message = f"{self.server_name}: {tokens.command} {rude_ircutil.format_standard_reply(tokens.params)}"
            if tokens.command != "NOTE":
                self.show_text(f"{message}\n", store=False)
            self.add_server_message(f"{message}\n")
        except Exception as e:
            logging.error(f"Error in prtcl_standard_reply ({tokens.command}): {e}")

    # Protocol Handlers
    def prtcl_ACCOUNT(self, tokens):
        """Handle the ACCOUNT message from the server and update accountname cache."""
        if self.log_on:
            logging.debug(f"ACCOUNT Token: {tokens}")
        try:
            prefix = tokens.source
            accountname = tokens.params[0]

            # Parse prefix into nick!user@host
            nick, user_host = self.parse_prefix(prefix)

            if accountname in self.NO_ACCOUNT:
                # User logged out. Say so only for someone who was known to be logged in.
                if nick in self.account_cache:
                    if self.log_on:
                        logging.info(f"{nick} logged out of their account")
                    if self.friends.is_friend(nick):
                        self.show_text(f"{nick} logged out of their account\n")
            else:
                if self.log_on:
                    logging.info(f"{nick} logged into account {accountname}")
                if self.friends.is_friend(nick):
                    self.show_text(f"{nick} logged into account {accountname}\n")
            self.cache_accountname(nick, accountname)  # The cache and the User Data window.
        except Exception as e:
            logging.error(f"Error in handle_account_message: {e}")

    # Capabilities worth asking for when the server lists them. away-notify, account-notify,
    # extended-join and sasl are requested separately.
    CAP_EXTRAS = ('server-time', 'multi-prefix', 'userhost-in-names', 'chghost', 'setname', 'account-tag', 'invite-notify', 'message-tags', 'echo-message', 'batch')
    # Values from ISUPPORT that change how names are compared and how targets are read.
    casemapping = 'rfc1459'
    statusmsg = ''

    def cap_reset(self):
        """Forget what the last connection negotiated. Called for every new connection."""
        self.handler_failures = set()  # Commands whose handler failed on this connection, so the user hears of each once.
        self.server_caps = {}      # Capability name -> value, as the server listed it.
        self.enabled_caps = set()  # Capabilities the server acknowledged.
        self.isupport = {}         # Every ISUPPORT token: name -> value.
        self.casemapping = 'rfc1459'
        self.statusmsg = ''
        self.cap_end_sent = False  # CAP END is sent once per connection, whatever the replies.
        self.monitored = {}        # Nicknames we asked the server to MONITOR on this connection, by folded name.
        self.cap_requested = set() # Capabilities already asked for, so a repeated LS or NEW doesn't ask again.
        self.send_limiter = SendLimiter(*self.limiter_settings())  # Paces what the user types. A new bucket per connection.
        self.rejoin_times = {}     # Folded channel -> when we were kicked and rejoined, for the rejoin limit.
        self.batches = {}          # Open IRCv3 batches: reference -> {type, params, parent, opened, channels}.
        self.last_msgid = {}       # Folded target -> the msgid tag of the last message seen there (message-tags).
        self.rx_decoder = codecs.getincrementaldecoder('utf-8')(errors='ignore')  # Bytes of a character cut by a read boundary wait here.

    async def cap_end(self):
        """End capability negotiation. The server needs it once, however many ACKs and NAKs arrive."""
        if self.cap_end_sent:
            return
        self.cap_end_sent = True
        await self.send_message("CAP END")

    def cap_read_list(self, text):
        """Remember the capabilities of a LS or NEW list."""
        for item in text.split():
            name, _, value = item.partition('=')
            self.server_caps[name.lower()] = value

    def decode_received(self, data):
        """Text of the bytes just read from the server.

        A read can end in the middle of a character. Decoding each read alone dropped that character,
        so the decoder keeps the first part of it until the rest arrives. Bytes that are not UTF-8 are
        skipped, as before. One decoder serves a whole connection and starts over with the next one.
        """
        decoder = getattr(self, 'rx_decoder', None)
        if decoder is None:
            decoder = self.rx_decoder = codecs.getincrementaldecoder('utf-8')(errors='ignore')
        return decoder.decode(data)

    def cap_extras_wanted(self):
        """The extra capabilities the server lists and we have not asked for yet."""
        return [cap for cap in self.CAP_EXTRAS
                if cap in self.server_caps and cap not in self.enabled_caps and cap not in self.cap_requested]

    async def cap_request(self, cap):
        """Ask for one capability, once per connection. The answer takes a moment, and in that time a
        second LS or NEW line would otherwise ask again and get a second ACK."""
        if cap in self.cap_requested:
            return
        self.cap_requested.add(cap)
        await self.send_message(f'CAP REQ :{cap}')

    def casefold(self, text):
        return rude_ircutil.casefold(text, self.casemapping)

    def limiter_settings(self):
        """``(burst, interval in seconds)`` from the config. A client without the settings is not limited."""
        return getattr(self, 'send_burst', 4), getattr(self, 'send_interval_ms', 0) / 1000

    async def pace(self, seconds):
        """The pause between lines of a multi-line send. The send limiter does this when it is on."""
        if not self.send_limiter.active:
            await asyncio.sleep(seconds)

    def echo_message_active(self):
        """True when the server echoes our own messages back (``echo-message``)."""
        return 'echo-message' in getattr(self, 'enabled_caps', ())

    def local_echo(self):
        """True when a line we send must be shown, stored and logged by the sender itself.

        With ``echo-message`` the server sends the line back and ``show_own_message`` does that, so doing it
        at the sending site as well would show every line twice.
        """
        return not self.echo_message_active()

    def is_own_nick(self, nickname):
        return bool(nickname) and self.casefold(nickname) == self.casefold(self.nickname)

    # A server that never closes a batch must not make the table grow, so there is a limit on how many are
    # kept and on how long one is kept.
    MAX_OPEN_BATCHES = 64
    BATCH_LIFETIME_SECONDS = 300
    # Batch types whose joins and quits are shown as one line per channel.
    GROUPED_BATCHES = ('netsplit', 'netjoin')

    def prtcl_BATCH(self, tokens):
        """``BATCH +ref type [params]`` opens a batch and ``BATCH -ref`` closes it."""
        if not tokens.params or len(tokens.params[0]) < 2:
            return
        sign, reference = tokens.params[0][0], tokens.params[0][1:]
        if sign == '+' and len(tokens.params) >= 2:
            now = time.monotonic()
            for old in [ref for ref, batch in self.batches.items() if now - batch['opened'] > self.BATCH_LIFETIME_SECONDS]:
                del self.batches[old]
            if len(self.batches) >= self.MAX_OPEN_BATCHES:
                del self.batches[next(iter(self.batches))]  # The oldest one.
            self.batches[reference] = {
                'type': tokens.params[1].lower(), 'params': tokens.params[2:], 'opened': now,
                'parent': tokens.tags.get('batch') if tokens.tags else None, 'channels': {}}
        elif sign == '-':
            batch = self.batches.pop(reference, None)
            if batch and batch['type'] in self.GROUPED_BATCHES:
                self.show_batch_summary(batch)

    def batch_for(self, tokens):
        """The open netsplit or netjoin batch a line belongs to, or None. A nested batch counts through its parent."""
        batches = getattr(self, 'batches', None)
        reference = tokens.tags.get('batch') if (batches and tokens.tags) else None
        for _ in range(8):  # Nesting is shallow. The limit only guards against a loop in the table.
            batch = batches.get(reference) if reference else None
            if batch is None or batch['type'] in self.GROUPED_BATCHES:
                return batch
            reference = batch['parent']
        return None

    def group_in_batch(self, tokens, channel, nickname):
        """Count a join or quit that is part of a netsplit or netjoin batch. True when it is, so the caller
        does not show it on its own. Nothing but the display changes: the user lists are updated as usual."""
        batch = self.batch_for(tokens)
        if batch is None:
            return False
        nicks = batch['channels'].setdefault(channel, [])
        if nickname not in nicks:
            nicks.append(nickname)
        return True

    SUMMARY_NAMES = 5

    def show_batch_summary(self, batch):
        """One line in each channel for the users of a netsplit or netjoin that has ended."""
        if not self.show_join_part_quit_nick:
            return
        split = batch['type'] == 'netsplit'
        servers = " ⇄ ".join(batch['params'][:2]) if batch['params'] else "the network"
        for channel, nicks in batch['channels'].items():
            names = ", ".join(self.ansi_color_nickname(nick) for nick in nicks[:self.SUMMARY_NAMES])
            more = len(nicks) - self.SUMMARY_NAMES
            names += f" and {more} more" if more > 0 else ""
            count = f"{len(nicks)} user{'s' if len(nicks) != 1 else ''}"
            if split:
                text = f"\x0304(←)\x0F Netsplit {servers}: {count} left {channel}: {names}\n"
            else:
                text = f"\x0312(→)\x0F Netjoin {servers}: {count} came back to {channel}: {names}\n"
            self.history_for(channel).append(text)
            if channel in self.gui.popped_out_channels.get(self.server_name, []):
                self.pipe_mode_to_pop_out(text, channel)
            elif channel == self.current_channel and self.is_displayed():
                self.show_text(text, store=False)

    def note_msgid(self, target, tokens):
        """Remember the ``msgid`` tag of a message, for ``chathistory`` and replies later."""
        msgid = tokens.tags.get('msgid') if tokens.tags else None
        if msgid:
            self.last_msgid[self.casefold(target)] = msgid

    def message_time(self, tokens):
        """When a message was sent: the server-time tag if the server gave one, else now."""
        value = tokens.tags.get('time') if tokens.tags else None
        return rude_ircutil.parse_server_time(value) or datetime.now()

    def sasl_reset(self):
        """Forget the SASL state of the last connection. Called for every new connection."""
        self.sasl_server_mechs = None   # What the server offers, or None while unknown.
        self.sasl_candidates = []       # Mechanisms still to try, best first.
        self.sasl_mech = None           # The exchange in progress.
        self.sasl_reader = rude_sasl.ChallengeReader()
        self.sasl_challenged = False    # The server answered the current mechanism with a challenge.
        self.sasl_started = False
        self.sasl_stop = False          # A local error ended the exchange. Do not try another mechanism.
        self.sasl_gave_up = False       # No mechanism could be started.
        self.sasl_ecdsa_private = None  # The loaded ECDSA key, when sasl_ecdsa_key names one that loads.

    def load_sasl_client_cert(self, context):
        """Present the SASL client certificate during the TLS handshake, when one is configured."""
        self.sasl_cert_loaded = False
        cert = (self.sasl_cert or '').strip()
        if not self.sasl_enabled or not cert:
            return
        cert = os.path.expanduser(cert)
        key = os.path.expanduser((self.sasl_key or '').strip()) or None
        try:
            # An encrypted key would make OpenSSL ask for a passphrase on the terminal. Refuse instead.
            context.load_cert_chain(cert, key, password=lambda: b'')
            self.sasl_cert_loaded = True
        except (OSError, ssl.SSLError, ValueError) as e:
            self.show_text(f"Could not load the SASL client certificate ({type(e).__name__}). It must be a PEM file without a passphrase.\n")
            logging.error(f"Could not load the SASL client certificate: {type(e).__name__}")

    def load_sasl_ecdsa_key(self):
        """Read the ECDSA key named by ``sasl_ecdsa_key``. Says why in the chat when it can't be used."""
        self.sasl_ecdsa_private = None
        path = (self.sasl_ecdsa_key or '').strip()
        if not path:
            return
        try:
            self.sasl_ecdsa_private = rude_sasl.load_ecdsa_key(os.path.expanduser(path))
        except rude_sasl.SaslError as e:
            self.show_text(f"Could not use the SASL ECDSA key: {e}\n")
            logging.error(f"{self.server_name}: Could not use the SASL ECDSA key: {e}")

    def sasl_read_cap_list(self, text):
        """Remember the mechanisms a ``sasl=`` capability value lists."""
        for cap in text.split():
            if cap.lower().startswith('sasl='):
                self.sasl_server_mechs = rude_sasl.parse_mechanisms(cap[5:])

    def sasl_update_server_mechs(self, tokens):
        """Numeric 908 lists what the server accepts. Drop candidates it does not offer."""
        if len(tokens.params) < 2:
            return
        mechs = rude_sasl.parse_mechanisms(tokens.params[1])
        if mechs:
            self.sasl_server_mechs = mechs
            self.sasl_candidates = [name for name in self.sasl_candidates if name in mechs]
            logging.info(f"{self.server_name}: The server accepts these SASL mechanisms: {', '.join(mechs)}")

    async def sasl_start(self):
        """Pick the mechanisms to try once the server has accepted the sasl capability."""
        if self.sasl_started:
            return
        self.sasl_started = True
        self.load_sasl_ecdsa_key()
        names, reason = rude_sasl.build_candidates(
            self.sasl_mechanism, self.sasl_server_mechs,
            have_cert=self.sasl_cert_loaded,
            have_password=bool(self.sasl_username and self.sasl_password),
            have_ecdsa_key=self.sasl_ecdsa_private is not None and bool(self.sasl_username))
        if not names:
            logging.warning(f"{self.server_name}: SASL was not started: {reason}")
            await self.sasl_give_up()
            return
        self.sasl_candidates = names
        if not await self.sasl_start_next():
            await self.sasl_give_up()

    async def sasl_start_next(self):
        """Send AUTHENTICATE for the next mechanism that can be built. Returns False when none is left."""
        while self.sasl_candidates:
            name = self.sasl_candidates.pop(0)
            try:
                mech = rude_sasl.create_mechanism(name, self.sasl_username or '', self.sasl_password or '',
                                                  ecdsa_key=self.sasl_ecdsa_private)
            except rude_sasl.SaslError as e:
                logging.warning(f"{self.server_name}: SASL {name} skipped: {e}")
                continue
            if name == 'PLAIN' and not self.ssl_enabled:
                self.show_text("Warning: SASL PLAIN over a connection without TLS sends your password in the clear.\n")
            self.sasl_mech = mech
            self.sasl_challenged = False
            self.sasl_reader.reset()
            logging.info(f"{self.server_name}: Trying SASL mechanism {name}.")
            await self.send_message(f"AUTHENTICATE {name}")
            return True
        return False

    async def sasl_give_up(self):
        """End negotiation without authenticating, so the server can finish registration."""
        self.sasl_gave_up = True
        self.sasl_mech = None
        await self.cap_end()

    async def sasl_try_next(self, tokens):
        """Handle 902, 904, 905 or 906. Returns True when another mechanism was started.

        902 (the nick is locked) and 905 (the message was too long) are final, so they never start another.

        A mechanism that checks a password is not followed by another one once the server has
        started its exchange, because the failure may be a wrong password and a second try
        counts as a second failed login.
        """
        failed = self.sasl_mech
        self.sasl_mech = None
        self.sasl_reader.reset()
        if failed is None or not self.sasl_enabled or self.sasl_stop or tokens.command in ("902", "905"):
            return False
        if self.sasl_challenged and failed.password_based:
            return False
        return await self.sasl_start_next()

    async def prtcl_AUTHENTICATE(self, tokens): 
        """Handle SASL authentication"""
        if not self.sasl_enabled:
            self.show_text(f"SASL is not enabled.\n")
            return  # Skip SASL if it's not enabled
        if self.sasl_mech is None or not tokens.params:
            return
        try:
            challenge = self.sasl_reader.feed(tokens.params[0])
            if challenge is None:
                return  # More pieces of this challenge are coming.
            self.sasl_challenged = True
            # SCRAM's key derivation can take over a second for a large iteration count, so it runs
            # in a thread. The window and the other connections keep going meanwhile.
            payload = await asyncio.to_thread(self.sasl_mech.respond, challenge)
            for line in rude_sasl.encode_authenticate(payload):
                await self.send_message(f"AUTHENTICATE {line}")
        except rude_sasl.SaslError as e:
            # Stop here: a bad server signature or nonce must not be retried with another mechanism.
            self.show_text(f"SASL {self.sasl_mech.name} stopped: {e}\n")
            logging.error(f"SASL {self.sasl_mech.name} stopped: {e}")
            self.sasl_stop = True
            self.sasl_reader.reset()
            await self.send_message("AUTHENTICATE *")

    def prtcl_AWAY(self, tokens):
        """Handle going away"""
        try:
            nickname = tokens.hostmask.nickname
            params = tokens.params

            if params:
                # User is away with a message
                away_message = str(tokens.params[0])
                away_status = f"Away: {away_message}"  # Set the away status message

                # Update the dictionaries.
                if nickname not in self.away_users_dict:
                    self.away_users_dict[nickname] = away_message

                if nickname in self.who_user_data:
                    user_details = self.who_user_data[nickname]
                    user_details['status'] = away_status  # Update the status
            else:
                # User is back (no params)
                if nickname in self.away_users_dict:
                    del self.away_users_dict[nickname]

                if nickname in self.who_user_data:
                    user_details = self.who_user_data[nickname]
                    user_details['status'] = "Active"  # Set status as Active

            self.gui.highlight_away_users()
            if nickname == self.nickname:
                self.gui.update_users_label()
        except Exception as e:
            logging.error(f"Error in handle_away: {e}")

    def channel_list_mode(self, command):
        """The mode letter behind /invitelist, /exceptlist or /quietlist, or None if the server has no such list.

        ISUPPORT names the letters for invite (INVEX) and exception (EXCEPTS) lists and falls back
        to I and e. A quiet list is q, which only counts when CHANMODES puts q among the list modes,
        because some servers use q for channel owners.
        """
        letter = {
            "invitelist": self.isupport.get('INVEX') or 'I',
            "exceptlist": self.isupport.get('EXCEPTS') or 'e',
            "quietlist": 'q',
        }[command]
        listed = getattr(self, 'chanmodes', {}).get('list', [])
        return letter if letter in listed else None

    async def request_channel_list(self, command, channel):
        """Ask the server for a channel's invite, exception or quiet list. The replies are shown by bprtcl_to_client."""
        if not channel or not channel.startswith(tuple(self.chantypes)):
            self.show_text(f"Usage: /{command} [channel]\n")
            return
        letter = self.channel_list_mode(command)
        if letter is None:
            self.show_text(f"{self.server_name} does not have that list.\n")
            return
        await self.send_message(f"MODE {channel} +{letter}")

    def note_hostmask(self, nickname, username, host):
        """Remember the username and host a user was last seen with."""
        if nickname and username and host:
            self.user_hostmasks[nickname] = (username, host)

    def known_userhost(self, nickname):
        """The ``(username, host)`` of a user, from WHO data first, or None if nothing has been seen."""
        details = self.who_user_data.get(nickname)
        if details and details.get('username') and details.get('host'):
            return details['username'], details['host']
        return self.user_hostmasks.get(nickname)

    def user_details(self, nickname):
        """What the User Data window shows. WHO data when there is some, else what the hostmask gives."""
        details = self.who_user_data.get(nickname)
        if details:
            return details
        userhost = self.user_hostmasks.get(nickname)
        if userhost is None:
            return None
        symbols = ''.join(self.mode_values)
        channels = [channel for channel, users in self.channel_users.items()
                    if any(user.lstrip(symbols) == nickname for user in users)]
        return {"nickname": nickname, "username": userhost[0], "host": userhost[1],
                "shared-channels": ", ".join(channels), "account": self.account_cache.get(nickname, "")}

    def prtcl_CHGHOST(self, tokens):
        """A user's username or host changed (the chghost capability)."""
        try:
            nickname = tokens.hostmask.nickname
            username, host = tokens.params[0], tokens.params[1]
            self.note_hostmask(nickname, username, host)
            details = self.who_user_data.get(nickname)
            if details:
                details['username'] = username
                details['host'] = host
            logging.info(f"{self.server_name}: {nickname} is now {username}@{host}")
        except Exception as e:
            logging.error(f"Error in prtcl_CHGHOST: {e}")

    def prtcl_SETNAME(self, tokens):
        """A user's real name changed (the setname capability)."""
        try:
            nickname = tokens.hostmask.nickname
            realname = tokens.params[0]
            details = self.who_user_data.get(nickname)
            if details:
                # A WHO reply carries the hop count before the real name. Keep it.
                hops = re.match(r'\d+ ', details.get('who_message', ''))
                details['who_message'] = (hops.group(0) if hops else '') + realname
            logging.info(f"{self.server_name}: {nickname} set the real name to {realname}")
        except Exception as e:
            logging.error(f"Error in prtcl_SETNAME: {e}")

    async def prtcl_CAP(self, tokens):
        """Handle CAPability negotiations"""
        if "LS" in tokens.params:
            self.sasl_read_cap_list(tokens.params[-1])
            self.cap_read_list(tokens.params[-1])
            if len(tokens.params) >= 4 and tokens.params[2] == '*':
                return  # A multi-line list. Ask for capabilities after its last line.
            await self.cap_request('away-notify')
            await self.cap_request('account-notify')
            await self.cap_request('extended-join')
            for cap in self.cap_extras_wanted():
                await self.cap_request(cap)
            if self.sasl_enabled:
                await self.send_message("CAP REQ :sasl")

        # Check if the server has acknowledged a capability request
        elif "ACK" in tokens.params:
            try:
                acknowledged_capabilities = tokens.params[2].split()
                for cap in acknowledged_capabilities:
                    if cap.startswith('-'):
                        self.enabled_caps.discard(cap[1:].lower())
                        self.cap_requested.discard(cap[1:].lower())
                    else:
                        self.enabled_caps.add(cap.lower())
                logging.info(f"{self.server_name}: Server acknowledged {' '.join(acknowledged_capabilities)}.")
                if all(cap.lower() in self.CAP_EXTRAS for cap in acknowledged_capabilities):
                    # An extra capability only. The ACKs of the main ones end the negotiation.
                    return

                # Handle away-notify ACK
                if "away-notify" in acknowledged_capabilities and not self.away_notify:
                    data = f"{self.server_name}: Server acknowledged away-notify capability.\n"
                    self.show_text(f"\n{self.server_name}: Server acknowledged away-notify capability.\n", store=False)
                    self.add_server_message(data)
                    self.away_notify = True

                # Handle account-notify ACK
                if "account-notify" in acknowledged_capabilities and not self.account_notify:
                    data = f"{self.server_name}: Server acknowledged account-notify capability.\n"
                    self.show_text(f"\n{self.server_name}: Server acknowledged account-notify capability.\n", store=False)
                    self.add_server_message(data)
                    self.account_notify = True

                if "extended-join" in acknowledged_capabilities and not self.extended_join:
                    data = f"{self.server_name}: Server acknowledged extended-join capability.\n"
                    self.show_text(f"\n{self.server_name}: Server acknowledged extended-join capability.\n", store=False)
                    self.add_server_message(data)
                    self.extended_join = True

                # Handle SASL ACK
                if "sasl" in acknowledged_capabilities and self.sasl_enabled:
                    data = f"{self.server_name}: Server acknowledged SASL capability.\n"
                    self.show_text(f"\n{self.server_name}: Server acknowledged SASL capability.\n", store=False)
                    self.add_server_message(data)
                    await self.sasl_start()

                if not self.sasl_enabled:
                    await self.cap_end()
                self.gui.scroll_on_channel_click()

            except Exception as e:
                logging.error(f"Error1 in handle_cap ACK block: {e}")

        # Handle capability rejection (NAK) if needed...
        elif "NAK" in tokens.params:
            try:
                rejected_capabilities = tokens.params[2].split()
                logging.warning(f"{self.server_name}: Server refused {' '.join(rejected_capabilities)}.")
                if all(cap.lower() in self.CAP_EXTRAS for cap in rejected_capabilities):
                    return  # An extra we could do without. It must not end the negotiation for the main ones.

                if "away-notify" in rejected_capabilities:
                    self.show_text(f"\n{self.server_name}: Server denied away-notify capability.\n", store=False)
                    self.away_notify = False

                if "account-notify" in rejected_capabilities:
                    self.show_text(f"\n{self.server_name}: Server denied account-notify capability.\n", store=False)
                    self.account_notify = False

                if "extended-join" in rejected_capabilities:
                    self.show_text(f"\n{self.server_name}: Server denied extended-join capability.\n", store=False)
                    self.extended_join = False

                if "sasl" in rejected_capabilities:
                    self.show_text(f"\n{self.server_name}: Server denied SASL capability.\n", store=False)
                    self.sasl_enabled = False

                if not self.sasl_enabled:
                    await self.cap_end()
                self.gui.scroll_on_channel_click()

            except Exception as e:
                logging.error(f"Error2 in handle_cap NAK block: {e}")

        elif "DEL" in tokens.params:
            try:
                for cap in tokens.params[-1].split():
                    cap = cap.lower()
                    self.server_caps.pop(cap, None)
                    self.enabled_caps.discard(cap)
                    self.cap_requested.discard(cap)
                    match cap:
                        case "away-notify": self.away_notify = False
                        case "account-notify": self.account_notify = False
                        case "extended-join": self.extended_join = False
            except Exception as e:
                logging.error(f"Error4 in handle_cap DEL block: {e}")

        elif "NEW" in tokens.params:
            try:
                self.sasl_read_cap_list(tokens.params[-1])
                self.cap_read_list(tokens.params[-1])
                # The names come in the last parameter, one string such as "away-notify account-notify".
                # A server that adds a capability later is asked for it like the one that listed it at the start.
                # Registration is over by now, so there is no CAP END to send.
                announced = {item.partition('=')[0].lower() for item in tokens.params[-1].split()}
                already_on = {"away-notify": self.away_notify, "account-notify": self.account_notify,
                              "extended-join": self.extended_join}
                for cap, enabled in already_on.items():
                    if cap in announced and not enabled:
                        await self.cap_request(cap)
                for cap in self.cap_extras_wanted():
                    await self.cap_request(cap)

            except Exception as e:
                logging.error(f"Error3 in handle_cap NEW block: {e}")

    def channel_line(self, channel, text):
        """Keep ``text`` in the channel's history, and show it if that channel is open or popped out."""
        history = self.channel_messages.setdefault(self.server, {}).setdefault(channel, [])
        history.append(text)
        popped = self.gui.popped_out_channels.get(self.server_name, ())
        if channel in popped:
            self.pipe_mode_to_pop_out(text, channel)
        elif channel == self.current_channel and self.gui.irc_client == self:
            self.show_text(text, store=False)

    def read_account_tag(self, tokens):
        """Learn the sender's account from an ``account`` tag (the account-tag capability).

        A message with no tag says nothing, since servers also send untagged lines, so only a tag is used.
        """
        try:
            account = tokens.tags.get('account') if tokens.tags else None
            if account and tokens.source and '!' in tokens.source:
                nick = tokens.source.split('!')[0]
                if self.account_cache.get(nick) != account:
                    self.cache_accountname(nick, account)
        except Exception as e:
            logging.error(f"Error in read_account_tag: {e}")

    async def prtcl_INVITE(self, tokens):
        """Handle inviting a user to a channel"""
        try:
            if self.is_ignored(tokens):
                return  # No notice, and no auto-join.
            inviter = tokens.source.split('!')[0]
            invitee = tokens.params[0]
            channel = tokens.params[1]
            if self.casefold(invitee) != self.casefold(self.nickname):
                # invite-notify: someone invited somebody else to a channel we are in. It is not for us to join.
                self.channel_line(channel, f"{inviter} has invited {invitee} to {channel}\n")
                return

            if self.unsafe_word(channel):
                # The name is not one word. Show it as it is, with its odd characters spelled out, and do not join.
                self.show_text(f"{inviter} has invited you to {channel!r}. Not joining: a channel name can't hold spaces or control characters.\n")
            elif self.auto_join_invite:
                message = f"{inviter} has invited you to join {channel}, Joining {channel}..."
                self.show_text(f"{message}\n")
                await self.join_and_who(channel)
            else:
                message = f"{inviter} has invited you to join {channel}"
                self.show_text(f"{message}\n")
        except Exception as e:
            logging.error(f"Error in handle_invite: {e}")

    # MONITOR: the server tells us when a watched nickname connects or leaves, even with no channel in common.
    monitored = None
    MONITOR_LINE = 400  # Longest list sent in one command, well inside the 512 byte line.

    def monitor_supported(self):
        """True when the server offers MONITOR. A ZNC passes ISUPPORT on but not the command."""
        return "MONITOR" in self.isupport and not self.znc_connection

    def monitor_limit(self):
        """How many nicknames the server lets us watch, or 0 when it states no limit."""
        value = self.isupport.get("MONITOR", "")
        return int(value) if value.isdigit() else 0

    async def monitor_add(self, nicks):
        """Ask the server to watch ``nicks``, up to its limit. Says so when some don't fit."""
        if not self.monitor_supported():
            return
        if self.monitored is None:
            self.monitored = {}
        limit = self.monitor_limit()
        new, skipped = [], []
        for nick in nicks:
            key = self.casefold(nick)
            if key in self.monitored or not nick or any(c in nick for c in " ,"):
                continue
            if limit and len(self.monitored) + len(new) >= limit:
                skipped.append(nick)
            else:
                new.append(nick)
                self.monitored[key] = nick
        for line in rude_ircutil.join_within("MONITOR + ", new, self.MONITOR_LINE):
            await self.send_message(line)
        if skipped:
            self.show_text(f"The server watches at most {limit} nicknames. Not watching: {', '.join(skipped)}\n")

    async def monitor_remove(self, nick):
        """Stop the server watching ``nick``."""
        if self.monitor_supported() and self.monitored and self.monitored.pop(self.casefold(nick), None):
            await self.send_message(f"MONITOR - {nick}")

    async def monitor_start(self):
        """Watch every friend. Called once registration is over, and again for each new connection."""
        self.monitored = {}
        if self.monitor_supported():
            self.friends.online_friends.clear()  # What we knew about last connection is stale. The server says who is on now.
            await self.monitor_add(self.friends.friend_list)

    def prtcl_monitor_online(self, tokens):
        """730: watched users are online. The list is ``nick!user@host`` entries."""
        for entry in tokens.params[-1].split(','):
            nick = entry.split('!')[0].strip()
            if nick and self.friends.is_friend(nick) and not self.friends.is_online(nick):
                self.friends.mark_online(nick)
                self.show_text(f"{nick} is online\n")
                try:
                    self.gui.trigger_desktop_notification(sender=None, usrchan=nick, message="is Online!")
                except Exception as e:
                    logging.error(f"Exception Caught in prtcl_monitor_online.trigger_desktop_notification: {e}")

    def prtcl_monitor_offline(self, tokens):
        """731: watched users are offline. Said only for a friend we had as online, so a connect is quiet."""
        for nick in tokens.params[-1].split(','):
            nick = nick.strip()
            if nick and self.friends.is_online(nick):
                self.friends.mark_offline(nick)
                self.show_text(f"{nick} is offline\n")

    def prtcl_monitor_full(self, tokens):
        """734: the list is full. The server did not add these nicknames."""
        refused = tokens.params[2] if len(tokens.params) > 3 else ""
        for nick in refused.split(','):
            if self.monitored:
                self.monitored.pop(self.casefold(nick), None)
        self.show_text(f"The server's watch list is full ({tokens.params[1]}). Not watching: {refused}\n")

    def prtcl_JOIN(self, tokens):
        """Handle joining a channel"""
        try:
            user_info = tokens.hostmask.nickname
            user_mask = tokens.hostmask
            channel = tokens.params[0]
            param_len = len(tokens.params)
            self.note_hostmask(user_info, user_mask.username, user_mask.hostname)
            self.update_nickname_colors(user_info, JOIN=True)
            colored_sender = self.ansi_color_nickname(user_info)
            if self.extended_join and param_len != 1:
                account = tokens.params[1]
                self.cache_accountname(user_info, account)

            friends_here = self.friends.friend_online(channel, user_info)
            if friends_here is not None:
                self.show_text(f"{friends_here}\n")
                if not self.friends.is_online(user_info):
                    try:
                        self.gui.trigger_desktop_notification(sender=None, usrchan=user_info, message="is Online!") 
                    except Exception as e:
                        logging.error(f"Exception Caught in prtcl_JOIN.trigger_desktop_notification: {e}")

                    self.friends.mark_online(user_info)

            # If the user joining is the client's user, return
            if user_info == self.nickname:
                self.adopt_channel_spelling(channel)
                self.confirm_join_key(channel)
                if self.znc_connection:
                    self.join_znc_channel(tokens)
                return

            if self.show_full_hostmask == True:
                join_message = f"\x0312(→)\x0F {user_mask} has joined channel {channel}\n"
            elif self.show_full_hostmask == False:
                join_message = f"\x0312(→)\x0F {colored_sender} has joined channel {channel}\n"

            # Update the message history for the channel
            if self.server not in self.channel_messages:
                self.channel_messages[self.server] = {}
            if channel not in self.channel_messages[self.server]:
                self.channel_messages[self.server][channel] = []

            show_event = self.show_join_part_quit_nick and not self.group_in_batch(tokens, channel, user_info)
            if show_event:
                self.channel_messages[self.server][channel].append(join_message)

            # Display the message in the text_widget only if the channel matches the current channel
            if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                if show_event:
                    self.show_text(join_message, store=False)
            if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                if show_event:
                    self.pipe_mode_to_pop_out(join_message, channel)

            # Check if the user is not already in the channel_users list for the channel
            if user_info not in self.channel_users.get(channel, []):
                # Add the user to the channel_users list
                self.channel_users.setdefault(channel, []).append(user_info)

            # Sort the user list for the channel
            sorted_users = self.sort_users(self.channel_users[channel], channel)

            # Update the user listbox for the channel with sorted users
            self.update_user_selector_list(channel)

        except Exception as e:
            logging.error(f"Error In handle_join: {e}")

    async def prtcl_KICK(self, tokens):
        """Handle the server KICK event"""
        if len(tokens.params) < 2:
            logging.warning(f"Ignored a KICK with too few parameters: {tokens.params}")
            return
        try:
            modes_to_strip = ''.join(self.mode_values)
            channel = tokens.params[0]
            kicked_nickname = self.channel_nick(channel, tokens.params[1])
            reason = tokens.params[2] if len(tokens.params) > 2 else 'No reason provided'
            colored_sender = self.ansi_color_nickname(kicked_nickname)

            # Update the message history for the channel
            if self.server not in self.channel_messages:
                self.channel_messages[self.server] = {}
            if channel not in self.channel_messages[self.server]:
                self.channel_messages[self.server][channel] = []

            # Display the kick message in the chat window only if the channel is the current channel
            kick_message_content = f"\x0304(←)\x0F {colored_sender} has been kicked from {channel} by {tokens.hostmask.nickname} ({reason})\n"
            self.channel_messages[self.server][channel].append(kick_message_content)

            if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                self.show_text(kick_message_content, store=False)
            if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                self.pipe_mode_to_pop_out(kick_message_content, channel)

            # Remove the user from the channel_users list for the channel
            user_found = False
            for user_with_symbol in self.channel_users.get(channel, []):
                # Check if the stripped user matches kicked_nickname
                if user_with_symbol.lstrip(modes_to_strip) == kicked_nickname:
                    user_found = True
                    self.channel_users[channel].remove(user_with_symbol)
                    break

            if user_found:
                # Update the user listbox for the channel
                current_modes = self.user_modes.get(channel, {})
                user_modes = current_modes.get(kicked_nickname, set())
                current_modes.pop(kicked_nickname, None)
                self.update_user_selector_list(channel)
        except Exception as e:
            logging.error(f"Error1 in handle_kick_event: {e}")

        if self.is_own_nick(kicked_nickname):
            try:
                if self.auto_rejoin:
                    await self.auto_rejoin_channel(channel)
                else:
                    await self.remove_kicked_channel(channel)
            except Exception as e:
                logging.error(f"Error2 in handle_kick_event upon attempting to remove kicked channel or auto_rejoin: {e}")

    def prtcl_MODE(self, tokens):
        """Handle setting or removing modes"""
        try:
            giver = tokens.source.split("!")[0]
            channel = tokens.params[0]
            if not channel.startswith(tuple(self.chantypes)):
                return  # A change to a user mode, such as "MODE rude +iw". It has no channel to track.
            mode_changes = tokens.params[1]
            user_params = tokens.params[2:]

            current_user_modes = self.user_modes.setdefault(channel, {})
            param_index = 0
            is_adding = None
            
            def log_mode_change(mode_char, message, mode_type="user", user=None):
                """Logs the mode change to the channel buffer."""
                if mode_char == '+':
                    color_code = '\x0303(+)\x0F' if mode_type == 'user' else '\x0304(!)\x0F'
                else:
                    color_code = '\x0304(-)\x0F' if mode_type == 'user' else '\x0312(Δ)\x0F'
                
                # Construct the log message
                log_message = f"{color_code} {message.strip()}\n"
                self._log_channel_message(channel, log_message)

            # Process Mode Changes
            for mode_char in mode_changes:
                if mode_char in '+-':
                    is_adding = mode_char == '+'
                    continue
                
                if is_adding is None:
                    continue 

                mode = mode_char
                stripped_mode = mode

                # Determine the parameter (if required)
                user_or_param = None
                if param_index < len(user_params):
                    # User/parameter is consumed for modes that require one
                    user_or_param = user_params[param_index]
                
                # Check the mode type based on self.chanmodes configuration
                chanmodes = self.chanmodes
                
                if stripped_mode in chanmodes.get('no_parameter', []) or \
                   stripped_mode in chanmodes.get('parameter', []) or \
                   stripped_mode in chanmodes.get('list', []) or \
                   stripped_mode in chanmodes.get('setting', []):

                    # A list mode (A) and a key mode (B) carry a parameter both ways. A limit-style
                    # mode (C) only when it is set, so "-l" leaves the next parameter for the next mode.
                    takes_param = (stripped_mode in chanmodes.get('list', [])
                                   or stripped_mode in chanmodes.get('parameter', [])
                                   or (is_adding and stripped_mode in chanmodes.get('setting', [])))
                    param_str = f" {user_or_param}" if user_or_param and takes_param else ""
                    
                    if is_adding:
                        msg = f"+{mode}{param_str} set for {channel} by {giver}"
                        log_mode_change('+', msg, mode_type="channel")
                    else:
                        msg = f"-{mode}{param_str} removed for {channel} by {giver}"
                        log_mode_change('-', msg, mode_type="channel")
                    
                    if takes_param:
                        param_index += 1
                    
                    continue
                
                # A user parameter is required for user modes
                if not user_or_param:
                    continue
                user_nick = self.channel_nick(channel, user_or_param)

                if is_adding:
                    # Add mode
                    current_user_modes.setdefault(user_nick, set()).add(mode)
                    msg = f"{user_nick} has been given mode +{mode} by {giver}"
                    log_mode_change('+', msg, mode_type="user")
                else:
                    # Remove mode
                    user_modes_set = current_user_modes.get(user_nick, set())
                    user_modes_set.discard(mode)
                    
                    if mode in self.mode_to_symbol:
                        # Update channel_users list by removing the symbol
                        symbol_to_remove = self.mode_to_symbol[mode]
                        strip = ''.join(self.mode_values)
                        self.channel_users[channel] = [
                            u.replace(symbol_to_remove, '') if u.lstrip(strip) == user_nick else u
                            for u in self.channel_users.get(channel, [])
                        ]

                    if not user_modes_set:
                        # Remove user from current_user_modes if they have no modes left
                        if user_nick in current_user_modes:
                            del current_user_modes[user_nick]
                    else:
                        current_user_modes[user_nick] = user_modes_set

                    msg = f"{user_nick} has had mode +{mode} removed by {giver}"
                    log_mode_change('-', msg, mode_type="user")

                param_index += 1 # Consume the user parameter

            self.user_modes[channel] = current_user_modes
            
            # State management
            sorted_users = self.sort_users(self.channel_users.get(channel, []), channel)
            self.channel_users[channel] = sorted_users
            self.update_user_selector_list(channel)
            if channel == self.current_channel:
                self.gui.update_nick_channel_label()
            
        except Exception as e:
            logging.error(f"Error in prtcl_MODE: {e}")

    async def prtcl_NICK(self, tokens):
        """Handle nickname changes"""
        try:
            modes_to_strip = ''.join(self.mode_values)
            old_nick = tokens.hostmask.nickname
            new_nick = tokens.params[0]
            nick_data = (old_nick, new_nick)
            userhost = self.user_hostmasks.pop(old_nick, None)
            if userhost:
                self.user_hostmasks[new_nick] = userhost
            # What WHO told us is about the person, so it follows them. Left under the old nick it
            # would be taken for whoever uses that nick next.
            who_data = self.who_user_data.pop(old_nick, None)
            if who_data is not None:
                who_data['nickname'] = new_nick
                self.who_user_data[new_nick] = who_data
            account = self.account_cache.pop(old_nick, None)  # A new nick doesn't change who is logged in.
            if account:
                self.account_cache[new_nick] = account
            self.update_nickname_colors(nick_data, NICK=True)
            message = f"\x0307(⟳)\x0F {old_nick} has changed their nickname to {new_nick}\n"

            # Update the user's nick in all channel_users lists they are part of
            for channel, users in self.channel_users.items():
                for idx, user_with_symbol in enumerate(users):
                    # Check if the stripped user matches old_nick
                    if user_with_symbol.lstrip(modes_to_strip) == old_nick:
                        # Extract the mode symbols from the old nickname
                        mode_symbols = ''.join([c for c in user_with_symbol if c in modes_to_strip])

                        # Replace old_nick with new_nick, retaining the mode symbols
                        users[idx] = mode_symbols + new_nick

                        # The modes are kept by bare nick, so they move with the user. Otherwise whoever
                        # takes the old nick next inherits the badge.
                        channel_modes = self.user_modes.get(channel, {})
                        if old_nick in channel_modes:
                            channel_modes[new_nick] = channel_modes.pop(old_nick)

                        # Update the user listbox for the channel if necessary
                        self.update_user_selector_list(channel)

                        # Display the nick change message in the channel
                        if self.server not in self.channel_messages:
                            self.channel_messages[self.server] = {}
                        if channel not in self.channel_messages[self.server]:
                            self.channel_messages[self.server][channel] = []
                        if self.show_join_part_quit_nick:
                            self.channel_messages[self.server][channel].append(f"\x0307(⟳)\x0F {old_nick} has changed their nickname to {new_nick}\n")

                        # Insert message into the text widget only if this is the current channel
                        if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                            if self.show_join_part_quit_nick:
                                self.show_text(message, store=False)
                        if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                            if self.show_join_part_quit_nick:
                                self.pipe_mode_to_pop_out(message, channel)

                        break

            self.prtcl_NICK_dm_helper(new_nick, old_nick)

            # If the old nickname is the same as the client's current nickname, update the client state
            if old_nick == self.nickname:
                await self.change_nickname(new_nick, is_from_token=True)

        except Exception as e:
            logging.error(f"Error in handle_nick: {e}")

    def prtcl_NICK_dm_helper(self, new_nick, old_nick):
        """
        A user we have a private chat with changed nickname: move the tab, its history, its pop-out and
        the saved open-DMs entry to the new name. Only this server's own state is touched, and the
        channel list on screen is redrawn only when this server is the one shown.
        """
        try:
            old_name = self.dm_name(old_nick)
            if old_name not in self.dm_list:
                return
            same_person = self.casefold(old_name) == self.casefold(new_nick)
            new_name = new_nick if same_person else self.dm_name(new_nick)
            merge = not same_person and new_name in self.dm_list  # A chat with the new nick is already open.

            def renamed(names):
                """``names`` with the old tab swapped for the new one, never listed twice."""
                names[:] = [new_name if name == old_name else name for name in names]
                seen = set()
                names[:] = [name for name in names if not (name in seen or seen.add(name))]

            renamed(self.dm_list)
            if old_name in self.joined_channels:
                renamed(self.joined_channels)
            elif new_name not in self.joined_channels:
                self.joined_channels.append(new_name)
            if old_name in self.cap_who_for_chan:
                renamed(self.cap_who_for_chan)

            server_messages = self.channel_messages.get(self.server, {})
            if old_name in server_messages:
                history = server_messages.pop(old_name)
                server_messages[new_name] = history + server_messages.get(new_name, []) if merge else history
            marks = self.highlighted_channels.get(self.server_name, {})
            if old_name in marks:
                marks[new_name] = marks.pop(old_name)
            if self.current_channel == old_name:
                self.current_channel = new_name

            if hasattr(self.gui, "rename_pop_out"):
                self.gui.rename_pop_out(self.server_name, old_name, new_name)
            spawn(self.save_dm_list(), loop=self.loop)
            self.update_gui_channel_list()  # Does nothing unless this server is the one on screen.
        except Exception as e:
            logging.error(f"Error updating DM nickname in prtcl_NICK_dm_helper: {e}")

    def prtcl_NOTICE(self, tokens):
        """Handle notices between users and to channels"""
        try:
            if self.echo_message_active() and tokens.hostmask and self.is_own_nick(tokens.hostmask.nickname):
                return False  # Our own NOTICE sent back. /notice already said it was sent.
            sender = tokens.hostmask if tokens.hostmask else "Server"
            target = tokens.params[0]
            message = tokens.params[1]
            data = f"NOTICE {sender} {target}: {message}\n"
            sdata = f"\nNOTICE {sender} {target}: {message}\n"
            ssender = str(sender).lower()
            smessage = str(message).lower()

            if ssender.startswith("nickserv") and "invalid password" in smessage:
                self.show_text(f"{sdata}", store=False)
                self.add_server_message(data)
                if self.log_on:
                    logging.info("Invalid password detected in NOTICE message.")
                return True  # Return True to indicate an "Invalid password" was detected

            if self.is_ignored(tokens):
                return False

            if message.startswith("\x01"):
                # A reply to one of our CTCP requests. Its control characters are not for display.
                text = self.handle_ctcp_reply(tokens.hostmask.nickname if tokens.hostmask else sender, message)
                self.show_text(f"\n{text}", store=False)
                self.add_server_message(text)
                return False

            # A notice to a channel is kept in that channel's history, with any @ or + prefix dropped.
            channel = rude_ircutil.strip_statusmsg(target, self.statusmsg, self.chantypes)
            if self.is_channel(channel):
                self.add_notice_to_history(channel, data)

            # Show it once: in the channel's pop-out if it has one, else in the window on screen.
            if channel in self.gui.popped_out_channels.get(self.server_name, []):
                self.pipe_mode_to_pop_out(data, channel)
            else:
                self.show_text(f"{sdata}", store=False)
            self.add_server_message(data)

            return False  # Return False to indicate no special case was detected
        except Exception as e:
            logging.error(f"Error in handle_notice_message: {e}")

    def prtcl_PART(self, tokens):
        """Handle leaving channels"""
        try:
            modes_to_strip = ''.join(self.mode_values)
            user_info = tokens.hostmask.nickname
            user_mask = tokens.hostmask
            channel = tokens.params[0]
            reason = tokens.params[1] if len(tokens.params) > 1 else None
            colored_sender = self.ansi_color_nickname(user_info)

            if reason:
                part_message = f"\x0304(←)\x0F {user_mask} has parted from channel {channel}: {reason}\n"
            else:
                part_message = f"\x0304(←)\x0F {user_mask} has parted from channel {channel}\n"

            if not self.show_full_hostmask:
                part_message = part_message.replace(str(user_mask), colored_sender)

            # Update the message history for the channel
            if self.server not in self.channel_messages:
                self.channel_messages[self.server] = {}
            if channel not in self.channel_messages[self.server]:
                self.channel_messages[self.server][channel] = []

            if self.show_join_part_quit_nick:
                self.channel_messages[self.server][channel].append(part_message)

            # Display the message in the text_widget only if the channel matches the current channel
            if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                if self.show_join_part_quit_nick:
                    self.show_text(part_message, store=False)
            if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                if self.show_join_part_quit_nick:
                    self.pipe_mode_to_pop_out(part_message, channel)

            if self.casefold(user_info) == self.casefold(self.nickname):
                # We left. Nobody in the channel is tracked any more.
                self.forget_channel_users(channel)
                return

            # Check if the user is in the channel_users list for the channel
            user_found = False
            for user_with_symbol in self.channel_users.get(channel, []):
                # Check if the stripped user matches user_info
                if user_with_symbol.lstrip(modes_to_strip) == user_info:
                    user_found = True
                    self.channel_users[channel].remove(user_with_symbol)
                    break

            if user_found:
                # Update the user listbox for the channel & Modes
                current_modes = self.user_modes.get(channel, {})
                user_modes = current_modes.get(user_info, set())
                current_modes.pop(user_info, None)
                self.update_user_selector_list(channel)

        except Exception as e:
            logging.error(f"Error in handle_part: {e}")

    async def prtcl_PING(self, tokens): 
        """Ping!"""
        await self.send_message(f'PONG {tokens.params[0]}')

    def prtcl_PONG(self, tokens):
        """Pong!"""
        try:
            pong_server = tokens.params[-1]  # Assumes the server name is the last parameter
            current_time = time.time()
            data = f"PONG from {pong_server}\n"
            if pong_server.startswith('irc'):
                pass
            elif self.znc_connection and '.' in pong_server:
                pass
            else:
                self.add_server_message(data)

            if self.ping_start_time is not None:
                ping_time = current_time - self.ping_start_time
                ping_time_formatted = f"{ping_time * 1000:.0f}ms"  # ping_time is in seconds
                self.gui.update_server_ping(self.server_name, ping_time_formatted)

            self.ping_start_time = None
        except Exception as e:
            logging.error(f"Error in handle_pong: {e}")

    def color_message_mentions(self, channel, message: str) -> str:
        """
        Searches the message body for any nicknames present in the currently active
        channel's user list and wraps them in their assigned 24-bit ANSI color codes.
        """

        if channel not in self.channel_users:
            # If the active channel list isn't loaded or doesn't exist, skip coloring.
            return message

        users = self.channel_users.get(channel, [])
        if not message or not users:
            return message

        # Lowercase nicks without their mode symbol. Rebuilt only when the user list or the symbols change.
        modes = self.mode_values
        cache_key = (tuple(users), tuple(modes))
        cached = self._mention_nick_cache.get(channel)
        if cached is None or cached[0] != cache_key:
            lowered_nicks = []
            for nickname in users:
                if nickname and nickname[0] in modes:
                    nickname = nickname[1:]
                if nickname:
                    lowered_nicks.append(nickname.lower())
            cached = self._mention_nick_cache[channel] = (cache_key, lowered_nicks)

        # Cheap substring test first, so the regex is built only from nicks that can match.
        lowered_message = message.lower()
        hits = {nick for nick in cached[1] if nick in lowered_message}
        if not hits:
            return message

        # One pass over the message. Longest nicks first so 'bobby' wins over 'bob'.
        pattern = _mention_regex(tuple(sorted(hits, key=lambda n: (-len(n), n))))
        return pattern.sub(lambda match: self.ansi_color_nickname(match.group(0)), message)

    async def prtcl_PRIVMSG(self, tokens, znc_privmsg=False):
            """Handle private messages between users, and messages to channels"""

            # The server sends our own line back after echo-message. It goes to show_own_message.
            if self.echo_message_active() and tokens.hostmask and self.is_own_nick(tokens.hostmask.nickname):
                await self.handle_echoed_privmsg(tokens, self.message_time(tokens))
                return

            if self.is_ignored(tokens):
                return

            when = self.message_time(tokens)
            timestamp = when.strftime('[%H:%M:%S] ')
            sender = tokens.hostmask.nickname
            self.note_hostmask(sender, tokens.hostmask.username, tokens.hostmask.hostname)
            target = rude_ircutil.strip_statusmsg(tokens.params[0], self.statusmsg, self.chantypes)
            message = tokens.params[1]
            self.note_msgid(sender if self.is_direct_message(target) else target, tokens)

            user_mode = self.get_user_mode(sender, target)
            mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''

            # Replace emojis in the message
            message_with_emojis = self.replace_incoming_emojis(message)

            # Process green text
            gmessage = self.green_texter(message_with_emojis) 

            if self.is_ctcp_command(message):
                await self.handle_ctcp(tokens)
                return

            if self.is_direct_message(target):
                sender = self.dm_name(sender)  # An open tab keeps its own capitalisation of the nick.
                target = await self.get_direct_message_target(sender, target)
                await self.prepare_direct_message(sender, target, gmessage, timestamp, mode_symbol, znc_privmsg, when=when)
            else:
                await self.handle_channel_message(sender, target, gmessage, timestamp, mode_symbol, znc_privmsg, when=when)

            await self.notify_user_if_mentioned(gmessage, target, sender, timestamp)

    def prtcl_QUIT(self, tokens):
        """Handle client connection termination"""
        try:
            modes_to_strip = ''.join(self.mode_values)
            user_info = tokens.hostmask.nickname
            user_mask = tokens.hostmask
            self.user_hostmasks.pop(user_info, None)
            self.who_user_data.pop(user_info, None)  # So the next user of this nick is looked up afresh.
            self.account_cache.pop(user_info, None)
            reason = tokens.params[0] if tokens.params else "No reason"
            colored_sender = self.ansi_color_nickname(user_info)
            if self.show_full_hostmask == True:
                quit_message = f"\x0304(←)\x0F {user_mask} has quit: {reason}\n"
            elif self.show_full_hostmask == False:
                quit_message = f"\x0304(←)\x0F {colored_sender} has quit: {reason}\n"

            # Remove the user from all channel_users lists
            for channel, users in self.channel_users.items():
                user_found = False
                for idx, user_with_symbol in enumerate(users):
                    # Check if the stripped user matches user_info
                    if user_with_symbol.lstrip(modes_to_strip) == user_info:
                        user_found = True
                        del self.channel_users[channel][idx]
                        show_event = self.show_join_part_quit_nick and not self.group_in_batch(tokens, channel, user_info)

                        # Update the message history for the channel
                        if self.server not in self.channel_messages:
                            self.channel_messages[self.server] = {}
                        if channel not in self.channel_messages[self.server]:
                            self.channel_messages[self.server][channel] = []
                        if show_event:
                            self.channel_messages[self.server][channel].append(quit_message)

                        # Display the message in the text_widget only if the channel matches the current channel
                        if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                            if show_event:
                                self.show_text(quit_message, store=False)
                                
                        if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                            if show_event:
                                self.pipe_mode_to_pop_out(quit_message, channel)

                        break

                if user_found:
                    # Update the user listbox for the channel & Modes
                    current_modes = self.user_modes.get(channel, {})
                    user_modes = current_modes.get(user_info, set())
                    current_modes.pop(user_info, None)
                    if user_info in self.away_users_dict:
                        del self.away_users_dict[user_info]
                    if user_info in self.dm_list and user_info == self.current_channel:
                        self.show_text(quit_message, store=False)
                    self.friends.mark_offline(user_info)
                    self.update_user_selector_list(channel)

        except Exception as e:
            logging.error(f"Error in handle_quit: {e}")

    def prtcl_005(self, tokens):
        """RPL_ISUPPORT"""
        # The first parameter is our own nickname and the last is the "are supported by this server"
        # text. Each token is read on its own, so one that can't be read doesn't hide the ones after it.
        for param in tokens.params[1:-1]:
            try:
                self.read_isupport_token(param)
            except Exception as e:
                logging.error(f"Error in handle_isupport reading '{param}': {e}")

        self.get_mode_lists()

    def read_isupport_token(self, param):
        """Apply one ISUPPORT token, such as ``PREFIX=(ov)@+`` or ``-MONITOR``."""
        name, _, value = param.partition("=")
        if name.startswith("-"):
            self.isupport.pop(name[1:], None)  # The server withdrew this token.
            return
        self.isupport[name] = value
        if name == "CASEMAPPING":
            self.casemapping = value.lower() or 'rfc1459'
        elif name == "STATUSMSG":
            self.statusmsg = value

        if param.startswith("PREFIX="):
            # "(ov)@+". An empty value means the server has no status prefixes.
            layout = re.fullmatch(r"\((.*)\)(.*)", value)
            if layout:
                self.mode_to_symbol = dict(zip(layout.group(1), layout.group(2)))
            elif not value:
                self.mode_to_symbol = {}
            else:
                logging.warning(f"{self.server_name}: Unreadable PREFIX value in ISUPPORT: {value!r}")

        elif param.startswith("CHANTYPES="):
            _, channel_types = param.split("=")
            if channel_types:  # An empty value would make every channel invalid.
                self.chantypes = list(channel_types)

        elif param.startswith("NICKLEN="):
            _, nick_len = param.split("=")
            self.nicknamelen = int(nick_len)

        elif param.startswith("CHANLIMIT="):
            _, chan_limit = param.split("=")
            # Groups look like "#&:10" or "#:120,&:". An empty count means no limit.
            limits = []
            for group in chan_limit.split(","):
                prefixes, _, count = group.partition(":")
                if count.isdigit():
                    limits.append((prefixes, int(count)))
            if limits:
                # Prefer the group that covers '#', otherwise the first group.
                self.chan_limit = next((n for p, n in limits if "#" in p), limits[0][1])

        elif param.startswith("CHANNELLEN="):
            _, channel_len = param.split("=")
            self.channellen = int(channel_len)

        elif param.startswith("TOPICLEN="):
            _, topic_len = param.split("=")
            self.topiclen = int(topic_len)

        elif param.startswith("CHANMODES="):
            _, chan_modes = param.split("=")
            mode_categories = chan_modes.split(',')
            if len(mode_categories) == 4:
                self.chanmodes = {
                    'list': list(mode_categories[0]),
                    'parameter': list(mode_categories[1]),
                    'setting': list(mode_categories[2]),
                    'no_parameter': list(mode_categories[3])
                }


    async def prtcl_322(self, tokens):
        """RPL_LIST"""
        try:
            channel_name = tokens.params[1]
            user_count = tokens.params[2]
            topic = tokens.params[3]
            # Add the channel information to a dictionary or list (to be implemented)
            self.gui.download_channel_list[channel_name] = {
                'user_count': user_count,
                'topic': topic
            }
        except Exception as e:
            logging.error(f"Error in handle_list_response: {e}")

    async def prtcl_323(self):
        """RPL_LISTEND"""
        try:
            channel_list_path = os.path.join(G_CONFIG_DIR, "channel_list.txt")

            with open(channel_list_path, "w", encoding='utf-8') as f:
                for channel, info in self.gui.download_channel_list.items():
                    f.write(f"{channel} - Users: {info['user_count']} - Topic: {info['topic']}\n")
        except Exception as e:
            logging.error(f"Error in save_channel_list_to_file: {e}")

    def prtcl_353(self, tokens): 
        """RPL_NAMREPLY: Processes the list of users in a channel and assigns a random color."""
        try:
            # tokens.params[2] is the channel name
            current_channel = tokens.params[2] 
            # tokens.params[3] is the list of users, space-separated
            raw_users = tokens.params[3].split(" ")
                
            # The first 353 of a NAMES reply replaces what is stored. A long reply is split over several
            # 353 lines and ends with one 366, so the later lines add to the list.
            if current_channel not in self.names_pending:
                self.names_pending.add(current_channel)
                self.channel_users[current_channel] = []
                self.user_modes.pop(current_channel, None)

            # Process each user token
            for raw_user in raw_users:
                # With multi-prefix an entry has every status symbol, highest first, and with
                # userhost-in-names it ends in !user@host. Keep the highest symbol and the nickname.
                symbols, user, userhost = rude_ircutil.parse_names_entry(raw_user, ''.join(self.mode_values))
                if not user:
                    continue
                username, _, host = userhost.partition('@')
                self.note_hostmask(user, username, host)
                raw_user = symbols[:1] + user

                # Add user to the channel list if they are new
                if raw_user not in self.channel_users[current_channel]:
                    self.channel_users[current_channel].append(raw_user)

                # Generate and Save Color to self.gui.nickname_colors
                # Check if the user already has a color assigned
                if user not in self.gui.nickname_colors:
                    # Generate a random hex color string
                    if user == self.nickname:
                        if self.gui.generate_nickname_colors:
                            self.gui.nickname_colors[user] = self.gui.main_nickname_color
                            self.gui.schedule_nickname_colors_save(bak_rewrite=True)
                        else:
                            self.gui.nickname_colors[user] = self.gui.window_fg
                    else:
                        if self.gui.generate_nickname_colors:
                            new_color = self.gui.generate_random_color()
                    
                            # Store the new color in the nickname_colors dictionary
                            self.gui.nickname_colors[user] = new_color
                            self.gui.schedule_nickname_colors_save(bak_rewrite=True)
                        else:
                            self.gui.nickname_colors[user] = self.gui.window_fg
                    self.gui.schedule_nickname_colors_save()

        except Exception as e:
            logging.error(f"Error in prtcl_353 (RPL_NAMREPLY): {e}")

    def prtcl_366(self, tokens):
        """RPL_ENDOFNAMES"""
        try:
            current_channel = tokens.params[1]
            self.names_pending.discard(current_channel)
            if current_channel:
                # Get the list of users for the current channel or an empty list if the key doesn't exist
                channel_users = self.channel_users.get(current_channel, [])
                # Sort the list of users
                sorted_users = self.sort_users(channel_users, current_channel)
                # Update the channel users with the sorted list
                self.channel_users[current_channel] = sorted_users
                # Update the user listbox
                self.update_user_selector_list(current_channel)

        except Exception as e:
            logging.error(f"Error in handle_names_list command 366: {e}")

    def prtcl_372(self, tokens):
        """RPL_MOTD"""
        try:
            motd_line = tokens.params[-1]  # Assumes the MOTD line is the last parameter
            self.motd_lines.append(motd_line)
        except Exception as e:
            logging.error(f"Error in handle_motd_line: {e}")

    def prtcl_375(self, tokens):
        """RPL_MOTDSTART"""
        try:
            self.motd_lines.clear()
            motd_start_line = tokens.params[-1]  # Assumes the introductory line is the last parameter
            self.motd_lines.append(motd_start_line)
        except Exception as e:
            logging.error(f"Error in handle_motd_start: {e}")

    def prtcl_376(self, tokens):
        """RPL_ENDOFMOTD"""
        try:
            full_motd = "\n".join(self.motd_lines)

            self.add_to_server_tab(full_motd + "\n")

            self.show_text(f"Message of the Day:\n{full_motd}\n", store=False)
            self.motd_lines.clear()
        except Exception as e:
            logging.error(f"Error in handle_motd_end: {e}")

    def prtcl_401(self, tokens):
        """
        Handle the "401" response, which indicates that a given nickname doesn't exist on the server.
        """
        try:
            if len(tokens.params) >= 2:
                # Extract the nickname from the second element of the list
                nickname = tokens.params[1]
                if nickname in self.away_users_dict:
                    del self.away_users_dict[nickname]
                self.whois_data.pop(nickname, None)
                self.whois_user_request = False

                self.show_text(f"The nickname '{nickname}' doesn't exist on the server.\n")
            else:
                if self.log_on:
                    logging.info("Invalid response format for '401'.")
                pass
        except Exception as e:
            logging.error(f"Error in handle_nickname_doesnt_exist: {e}")

    async def prtcl_433(self, tokens):
        """ERR_NICKNAMEINUSE"""
        try:
            source = tokens.source
            user = tokens.params[1]
            message = f"""{tokens.params[2]}"""
            data = f"{source} {user}: {message}\n"

            self.add_server_message(data)
        except Exception as e:
            logging.error(f"Error in command_433: {e}")

    async def prtcl_903(self):
        """RPL_SASLSUCCESS"""
        if not self.sasl_enabled:
            self.show_text(f"SASL is not enabled.\n")
            return  # Skip SASL if it's not enabled
        name = f" with {self.sasl_mech.name}" if self.sasl_mech else ""
        self.sasl_mech = None
        logging.info(f"{self.server_name}: SASL authentication successful{name}.")
        await self.cap_end()

    async def m_prtcl_BadChannelName(self, tokens):
        # Extract the channel name and reason from the tokens
        try:
            channel = tokens.params[1]
            reason = tokens.params[2] if len(tokens.params) > 2 else "Invalid channel name"

            # Combine information into a message to display to the user
            message = f"Cannot join channel {channel} - {reason}"
            self.show_text(f"{message}\n")
            if channel in self.joined_channels:
                await self.send_message(f'PART {channel}')
                self.joined_channels.remove(channel)
                self.update_gui_channel_list()
        except Exception as e:
            logging.error(f"Error in handle_bad_channel_name: {e}")

    def m_prtcl_ChannelJoinUnable(self, tokens):
        try:
            channel = tokens.params[1]
            reason = tokens.params[2] if len(tokens.params) > 2 else ""

            # Combine information into one message
            message = f"Cannot join channel {channel} - {reason}"
            self.show_text(f"{message}\n", store=False)
            self.add_server_message(message)

            # A key the server refused is no use on the next try, and a refused join confirms nothing.
            self.pending_join_keys.pop(self.casefold(channel), None)
            if tokens.command == "475":
                self.channel_keys.pop(self.casefold(channel), None)

            # Make sure to remove the channel 
            if channel in self.joined_channels:
                self.joined_channels.remove(channel)
                self.update_gui_channel_list()
        except Exception as e:
            logging.error(f"Error in unable_to_join_channel: {e}")

    # Command Handlers
    async def cmd_broadcast(self, args):
        colored_sender = self.ansi_color_nickname(self.nickname)
        if len(args) > 2:
            channels = args[1].split(',')
            message = rude_ircutil.text_after(args, 2)

            for channel in channels:
                if channel.startswith(tuple(self.chantypes)):
                    if self.use_time_stamp:
                        timestamp = datetime.now().strftime('[%H:%M:%S]')
                    else:
                        timestamp = ""
                    user_mode = self.get_user_mode(self.nickname, channel)
                    mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''
                    if not await self.send_user_message(f"PRIVMSG {channel} :{message}"):
                        return
                    if self.local_echo():
                        await self.append_to_channel_history(channel, message, mode_symbol, is_action=False)
                    self.show_text(f"Message Sent To: {channel}\n")
                    if self.local_echo() and channel == self.current_channel:
                        self.show_text(f"{timestamp} <{mode_symbol}{colored_sender}> {message}\n", store=False)

                else:
                    self.show_text(f"Error: bad channel {channel}\n")
            return
        else:
            self.show_text(f"Error: /broadcast #channel,#channel,#channel <your message here>\n")
            return

    async def cmd_cowsay(self, args):
        try:
            channel = self.sendable_channel()
            if channel is None:
                return
            user_mode = self.get_user_mode(self.nickname, channel)
            mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''

            if len(args) > 1:
                file_name_arg = args[1]

                # An argument that names a fortune list sends from it. Anything else is text for the cow.
                if self.fortune_match(file_name_arg):
                    await self.fortune_cowsay(mode_symbol, file_name_arg)
                else:
                    # If not a valid file name, consider the rest of the arguments as a custom message
                    custom_message = rude_ircutil.text_after(args, 1)
                    await self.cowsay_custom_message(custom_message, mode_symbol)
            else:
                await self.fortune_cowsay(mode_symbol)
        except Exception as e:
            logging.error(f"Error in Cowsay command: {e}")
            self.show_text(f"The cow could not say that: {e}\n")

    def cmd_cq(self, args):
        if len(args) < 2:
            self.show_text("Usage: /cq <nickname>\n")
            return

        nickname = args[1]

        if nickname.startswith(tuple(self.chantypes)):
            self.show_text(f"{nickname} is a channel, not a nickname.\n")
            return

        if nickname in self.joined_channels:
            self.close_dm(nickname)
        else:
            self.show_text(f"No open private message with {nickname}.\n")

    async def cmd_fortune(self, file_name=None):
        """Choose a random fortune from one of the lists"""
        colored_sender = self.ansi_color_nickname(self.nickname)
        selected_channel = self.sendable_channel()
        if selected_channel is None:
            return
        user_mode = self.get_user_mode(self.nickname, selected_channel)
        mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''
        timestamp = datetime.now().strftime('[%H:%M:%S] ')
        chosen_fortune, problem = self.pick_fortune(file_name)
        if problem:
            self.show_text(f"{problem}\n")
            return

        for line in chosen_fortune.split('\n'):
            if self.use_time_stamp == True:
                formatted_message = f"{timestamp}<{mode_symbol}{colored_sender}> {line}\n"
            elif self.use_time_stamp == False:
                formatted_message = f"<{mode_symbol}{colored_sender}> {line}\n"
            if not await self.send_user_message(f'PRIVMSG {selected_channel} :{line}'):
                return
            await self.pace(0.4)
            if self.local_echo():
                await self.append_to_channel_history(selected_channel, line, mode_symbol)
                if self.echoes_here(selected_channel):
                    self.show_text(formatted_message, store=False)

    async def cmd_invite(self, args):
        if len(args) < 3:
            self.show_text("Usage: /invite <user> <channel>\n")
            return
        user = args[1]
        channel = args[2]
        await self.send_message(f'INVITE {user} {channel}')
        self.show_text(f"Invited {user} to {channel}\n")

    def split_channel_argument(self, args):
        """Split ``args`` into ``(channel, rest)``. A leading channel name is used, else the selected channel."""
        if args and args[0].startswith(tuple(self.chantypes)):
            return args[0], args[1:]
        return self.command_channel, args

    def modes_per_line(self):
        """How many modes with a parameter one MODE line may carry, from ISUPPORT."""
        value = self.isupport.get('MODES')
        if value is None:
            return 3
        try:
            return max(1, int(value))
        except ValueError:
            return 12  # MODES with no number means the server sets no limit.

    def is_channel(self, name):
        return bool(name) and name.startswith(tuple(self.chantypes))

    _STATUS_MODES = {"op": "+o", "deop": "-o", "voice": "+v", "devoice": "-v"}

    async def cmd_status_mode(self, command, args):
        """/op, /deop, /voice and /devoice, for one or more nicknames."""
        channel, nicks = self.split_channel_argument(args[1:])
        strip = ''.join(self.mode_values)
        nicks = [nick for nick in (n.lstrip(strip) for n in nicks) if nick]
        if not self.is_channel(channel) or not nicks:
            self.show_text(f"Usage: /{command} [channel] <nickname> [nickname...]\n")
            return
        sign, letter = self._STATUS_MODES[command]
        for group in rude_ircutil.chunked(nicks, self.modes_per_line()):
            await self.send_message(f"MODE {channel} {sign}{letter * len(group)} {' '.join(group)}")

    def ban_mask(self, target):
        """Turn a nickname or a partial mask into a ban mask.

        Returns ``(mask, known)``. ``known`` is False when a nickname had no host on record, so the
        mask only matches that nickname.
        """
        if '@' in target and '!' not in target:
            return f"*!{target}", True
        if '!' in target or '@' in target:
            return target, True
        userhost = self.known_userhost(target)
        if userhost:
            return f"*!*@{userhost[1]}", True
        return f"{target}!*@*", False

    def ban_masks(self, targets, strip):
        masks = []
        for target in targets:
            target = target.lstrip(strip)
            if not target:
                continue
            mask, known = self.ban_mask(target)
            if not known:
                self.show_text(f"No host is known for {target}, so the mask is {mask}\n")
            masks.append(mask)
        return masks

    async def cmd_ban(self, command, args):
        """/ban and /unban, for nicknames or masks."""
        channel, targets = self.split_channel_argument(args[1:])
        masks = self.ban_masks(targets, ''.join(self.mode_values))
        if not self.is_channel(channel) or not masks:
            self.show_text(f"Usage: /{command} [channel] <nickname or mask> [...]\n")
            return
        sign = "+" if command == "ban" else "-"
        for group in rude_ircutil.chunked(masks, self.modes_per_line()):
            await self.send_message(f"MODE {channel} {sign}{'b' * len(group)} {' '.join(group)}")
        self.show_text(f"{'Banned' if sign == '+' else 'Unbanned'} {', '.join(masks)} in {channel}\n")

    async def cmd_kickban(self, args):
        """/kickban <nickname> [channel] [reason]: ban the host, then kick."""
        if len(args) < 2:
            self.show_text("Usage: /kickban <nickname> [channel] [reason]\n")
            return
        nick = args[1].lstrip(''.join(self.mode_values))
        channel, reason = self.split_channel_argument(args[2:])
        reason_words = len(reason)
        if not self.is_channel(channel) or not nick:
            self.show_text("Usage: /kickban <nickname> [channel] [reason]\n")
            return
        masks = self.ban_masks([nick], '')
        await self.send_message(f"MODE {channel} +b {masks[0]}")
        reason = rude_ircutil.text_after(args, len(args) - reason_words)
        await self.send_message(f"KICK {channel} {nick}" + (f" :{reason}" if reason else ""))
        self.show_text(f"Banned {masks[0]} and kicked {nick} from {channel}\n")

    async def cmd_oper(self, user_input):
        """/oper <name> <password>. The password is never echoed, stored in the log, or kept in the input history."""
        parts = user_input.split(None, 2)
        if len(parts) < 3:
            self.show_text("Usage: /oper <name> <password>\n")
            return
        self.expect_reply("oper")
        await self.send_message(f"OPER {parts[1]} {parts[2]}")
        self.show_text(f"Sent OPER request as {parts[1]}\n")

    def cmd_cancel(self):
        """/cancel drops the lines that are still waiting for their turn."""
        count = self.send_limiter.cancel()
        if count:
            self.show_text(f"Stopped. {count} line{'s' if count != 1 else ''} will not be sent.\n")
        else:
            self.show_text("Nothing is waiting to be sent.\n")

    def cmd_caps(self, args):
        """/caps lists the capabilities of this connection. /caps <name> says where one stands."""
        enabled = set(getattr(self, 'enabled_caps', ()))
        requested = set(getattr(self, 'cap_requested', ()))
        offered = dict(getattr(self, 'server_caps', {}))
        name = args[1] if len(args) > 1 else None
        for line in rude_ircutil.capability_report(offered, enabled, requested, name):
            self.show_text(line + "\n")

    def cmd_saslkey(self, args):
        """/saslkey shows the public key of the configured ECDSA key. /saslkey new <file> makes a key file."""
        try:
            if len(args) >= 2 and args[1].lower() == "new":
                if len(args) != 3:
                    self.show_text("Usage: /saslkey new <file>\n")
                    return
                path = os.path.expanduser(args[2])
                pem = rude_sasl.new_ecdsa_key_pem()
                try:
                    # O_EXCL: never overwrite a key that is already there. 0600: only you can read it.
                    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    self.show_text(f"{path} already exists. Pick another file name.\n")
                    return
                except OSError as e:
                    self.show_text(f"Could not create {path}: {e.strerror or type(e).__name__}\n")
                    return
                with os.fdopen(descriptor, "w", encoding="ascii") as f:
                    f.write(pem)
                key = rude_sasl.load_ecdsa_key(path)
                self.show_text(f"Made a new ECDSA key in {path}. Set it as the SASL ECDSA key file for {self.server_name}.\n")
            elif len(args) == 1:
                path = (self.sasl_ecdsa_key or "").strip()
                if not path:
                    self.show_text("No SASL ECDSA key file is set. Use /saslkey new <file> to make one.\n")
                    return
                key = rude_sasl.load_ecdsa_key(os.path.expanduser(path))
            else:
                self.show_text("Usage: /saslkey [new <file>]\n")
                return
            self.show_text("Register the key with services, while identified:\n"
                           f"/msg NickServ SET PUBKEY {rude_sasl.ecdsa_public_key_text(key)}\n")
        except rude_sasl.SaslError as e:
            self.show_text(f"{e}\n")

    async def cmd_knock(self, user_input):
        """/knock <channel> [message]"""
        parts = user_input.split(None, 2)
        if len(parts) < 2 or not self.is_channel(parts[1]):
            self.show_text("Usage: /knock <channel> [message]\n")
            return
        await self.send_message(f"KNOCK {parts[1]}" + (f" :{parts[2]}" if len(parts) > 2 else ""))
        self.show_text(f"Knocked on {parts[1]}\n")

    _SERVER_QUERIES = {
        "motd": "MOTD", "lusers": "LUSERS", "admin": "ADMIN",
        "info": "INFO", "version": "VERSION", "stats": "STATS",
    }

    SEARCH_CHANNEL = "!SEARCH!"

    async def cmd_server_query(self, command, args):
        """/motd, /lusers, /admin, /info, /version and /stats. Most take an optional server name."""
        rest = args[1:]
        if command == "stats":
            if not rest:
                self.show_text("Usage: /stats <letter> [server]\n")
                return
        elif command == "lusers":
            if rest:
                self.show_text("Usage: /lusers\n")
                return
        elif len(rest) > 1:
            self.show_text(f"Usage: /{command} [server]\n")
            return
        self.expect_reply(command)
        await self.send_message(' '.join([self._SERVER_QUERIES[command], *rest]))

    def open_search_channel(self):
        """Add the !SEARCH! tab to the channel list if it isn't there, like /help does for !HELP!."""
        channel = self.SEARCH_CHANNEL
        self.channel_messages.setdefault(self.server, {}).setdefault(channel, [])
        if channel not in self.joined_channels:
            self.joined_channels.append(channel)
            if channel not in self.cap_who_for_chan:
                self.cap_who_for_chan.append(channel)
            self.gui.channel_topics.setdefault(self.server_name, {})[channel] = "SEARCH"
            self.update_gui_channel_list()
            self.gui.update_channel_label()

    def cmd_search(self, user_input):
        """/search [-a] <text>: look through the stored history of this channel, or of every channel with -a.

        Each search is added to the !SEARCH! tab, newest at the bottom. The chat you typed in gets a one line summary.
        """
        parts = user_input.split(None, 1)
        text = parts[1].strip() if len(parts) > 1 else ""
        everywhere = text.startswith("-a ") or text == "-a"
        if everywhere:
            text = text[2:].strip()
        if not text:
            self.show_text("Usage: /search [-a] <text>\n")
            return
        history = self.channel_messages.get(self.server, {})
        searched = self.command_channel
        channels = [name for name in history if name != self.SEARCH_CHANNEL] if everywhere else [searched]
        groups = []
        total = 0
        for channel in channels:
            count, lines = rude_ircutil.search_lines(history.get(channel, []), text, limit=None)
            total += count
            groups.append((channel, lines))
        # The newest matches overall, not the ones from the channels that happen to come last.
        shown = rude_ircutil.newest_matches(groups) if everywhere else groups[0][1][-50:]
        where = "every channel" if everywhere else str(searched)

        if not total:
            block = [f"Search for '{text}' in {where}: no matches\n"]
        else:
            note = f", showing the last {len(shown)}" if total > len(shown) else ""
            block = [f"Search for '{text}' in {where}: {total} {'match' if total == 1 else 'matches'}{note}\n"]
            block += [f"{line}\n" for line in shown]
        block.append("_________\n")

        self.open_search_channel()
        self.history_for(self.SEARCH_CHANNEL).extend(block)
        if self.current_channel == self.SEARCH_CHANNEL:
            self.gui.insert_text_widget("".join(block))
        elif searched != self.SEARCH_CHANNEL:
            outcome = f"{total} {'match' if total == 1 else 'matches'}" if total else "no matches"
            self.show_text(f"Search for '{text}': {outcome}. See {self.SEARCH_CHANNEL} in the channel list.\n", store=False)

    async def cmd_kick(self, args):
        modes_to_strip = ''.join(self.mode_values)
        if len(args) < 3:
            self.show_text("Usage: /kick <user> <channel> [reason]\n")
            return
        user = args[1].lstrip(modes_to_strip)
        channel = args[2]
        reason = rude_ircutil.text_after(args, 3) if len(args) > 3 else None
        kick_message = f'KICK {channel} {user}' + (f' :{reason}' if reason else '')
        await self.send_message(kick_message)
        self.show_text(f"Kicked {user} from {channel} for {reason}\n")

    async def cmd_mac(self, args):
        colored_sender = self.ansi_color_nickname(self.nickname)
        if len(args) < 2:
            available_macros = ", ".join(self.ASCII_ART_MACROS.keys())
            self.show_text(f"Available ASCII art macros: {available_macros}\n")
            self.show_text("Usage: /mac <macro_name>\n")
            return

        macro_name = args[1]
        if macro_name not in self.ASCII_ART_MACROS:
            self.show_text(f"Unknown ASCII art macro: {macro_name}. Type '/mac' to see available macros.\n")
            return

        selected_channel = self.sendable_channel()  # A pop-out sends to its own channel
        if selected_channel is None:
            return
        user_mode = self.get_user_mode(self.nickname, selected_channel)
        mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''

        current_time = datetime.now().strftime('[%H:%M:%S] ')
        for line in self.ASCII_ART_MACROS[macro_name].splitlines():
            formatted_message = self.format_message(line, current_time)
            if not await self.send_user_message(f'PRIVMSG {selected_channel} :{formatted_message}'):
                return
            await self.pace(0.4)
            if self.local_echo():
                if self.echoes_here(selected_channel):
                    if self.use_time_stamp:
                        self.show_text(f"{current_time}<{mode_symbol}{colored_sender}> {formatted_message}", store=False)
                    else:
                        self.show_text(f"<{mode_symbol}{colored_sender}> {formatted_message}", store=False)

                await self.append_to_channel_history(selected_channel, line, mode_symbol)

    async def cmd_me(self, args):
        channel = self.sendable_channel(dcc_chat=True)
        if channel is None:
            return
        colored_sender = self.ansi_color_nickname(self.nickname)
        action_message = rude_ircutil.text_after(args, 1)
        escaped_input = self.escape_color_codes(action_message)
        formatted_message = f"* {colored_sender} {escaped_input}"

        if channel.startswith("="):
            if not await self.send_dcc_chat_line(channel, escaped_input, action=True):
                return
        elif not await self.send_user_message(f'PRIVMSG {channel} :\x01ACTION {escaped_input}\x01'):
            return

        await self.register_user_activity()
        if not self.local_echo() and not channel.startswith("="):
            return  # The server sends the line back, and show_own_message draws it.
        self.log_message(self.server_name, channel, self.nickname, escaped_input, is_sent=True, is_action=True)

        timestamp = datetime.now().strftime('[%H:%M:%S] ')
        colored_content = self.color_message_mentions(channel, formatted_message)
        if self.use_time_stamp == True:
            self.show_text(f"{timestamp}{colored_content}\n")
        elif self.use_time_stamp == False:
            self.show_text(f"{colored_content}\n")

        # Save the action message to the channel_messages dictionary
        if self.server not in self.channel_messages:
            self.channel_messages[self.server] = {}
        if channel not in self.channel_messages[self.server]:
            self.channel_messages[self.server][channel] = []
        if self.use_time_stamp == True:
            self.channel_messages[self.server][channel].append(f"{timestamp}{colored_content}\n")
        elif self.use_time_stamp == False:
            self.channel_messages[self.server][channel].append(f"{colored_content}\n")

    def cmd_mentions(self):
        mentions_channel = f"!MENTIONS!"
        if mentions_channel not in self.joined_channels:
            self.joined_channels.append(mentions_channel)
            if mentions_channel not in self.cap_who_for_chan:
                self.cap_who_for_chan.append(mentions_channel)
            self.update_gui_channel_list()
            self.gui.update_channel_label()

        self.history_for(mentions_channel)

        for target, messages in self.mentions.items():
            mention_header = f"Mentions for {target}:\n"
            self.channel_messages[self.server][mentions_channel].append(mention_header)
            for message in messages:
                mention_message = f" - {message}\n"
                self.channel_messages[self.server][mentions_channel].append(mention_message)

        # Update the GUI to show the new mentions in the mentions channel
        self.gui.insert_and_scroll()

    async def cmd_mock(self, args):
        colored_sender = self.ansi_color_nickname(self.nickname)
        try:
            if self.use_time_stamp:
                timestamp = datetime.now().strftime('[%H:%M:%S]')
            else:
                timestamp = ""

            channel = self.sendable_channel()
            if channel is None:
                return
            user_mode = self.get_user_mode(self.nickname, channel)

            mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''

            user_input = rude_ircutil.text_after(args, 1)
            genmock = RudeMock(user_input)

            mock_em = genmock.generate_mock()

            if not await self.send_user_message(f"PRIVMSG {channel} :{mock_em}"):
                return
            if self.local_echo():
                await self.append_to_channel_history(channel, mock_em, mode_symbol, is_action=False)
                self.show_text(f"{timestamp} <{mode_symbol}{colored_sender}> {mock_em}\n")

        except Exception as e:
            logging.error(f"Error in mocker: {e}")

    async def cmd_notice(self, args):
        if len(args) < 3:
            self.show_text("Usage: /notice <target> <message>\n")
            return
        target = args[1]
        message = rude_ircutil.text_after(args, 2)
        if not await self.send_user_message(f'NOTICE {target} :{message}'):
            return
        self.show_text(f"Sent NOTICE to {target}: {message}\n")

    async def cmd_query(self, args, timestamp):
        modes_to_strip = ''.join(self.mode_values)
        if len(args) < 2:
            self.show_text(f"Error: Please provide a nickname for the query command.\n")
            return

        nickname = args[1]
        message = rude_ircutil.text_after(args, 2)

        # Remove @ and + symbols from the nickname
        nickname = self.dm_name(nickname.lstrip(modes_to_strip))

        already_open = nickname in self.joined_channels
        if not already_open:
            self.open_dm(nickname)
        elif not message:
            self.show_text(f"You already have a DM open with {nickname}.\n")
            return

        # The text goes out whether or not the chat was open before.
        if message:
            if not await self.send_user_message(f"PRIVMSG {nickname} :{message}"):
                return
            if not self.local_echo():
                return
            self.query_msg_handler(nickname, message, timestamp)
            if self.echoes_here(nickname):
                colored_sender = self.ansi_color_nickname(self.nickname)
                stamp = timestamp if self.use_time_stamp else ""
                self.show_text(f"{stamp}<{colored_sender}> {message}\n", store=False)

    async def cmd_watch(self, args):
        if len(args) > 1:
            user = args[1]

            if user.startswith('+'):
                added_friend = self.friends.add_friend(user[1:])
                self.show_text(f"{added_friend}\n")
                await self.monitor_add([user[1:]])
            if user.startswith('-'):
                removed_friend = self.friends.remove_friend(user[1:])
                self.show_text(f"{removed_friend}\n")
                await self.monitor_remove(user[1:])
                self.friends.mark_offline(user[1:])
        else:
            watch_list = self.friends.show_friend_list()
            self.show_text("Error: /watch [+/-]nickname, Example: /watch +Rude to add, /watch -Rude to remove.\n")
            self.show_text(f"{watch_list}\n")

    async def cmd_who(self, args):
        """
        Handle the WHO command entered by the user.
        """
        if not args:
            # General WHO
            await self.send_message('WHO')
        elif any(args[0].startswith(prefix) for prefix in self.chantypes):
            # WHO on a specific channel
            channel = args[0]
            await self.send_who(channel)

            if channel not in self.cap_who_for_chan:
                self.cap_who_for_chan.append(channel)
        else:
            # WHO with mask or user host
            mask = args[0]
            await self.send_who(mask)

    async def cmd_whois(self, target): await self.send_message(f'WHOIS {target}')
