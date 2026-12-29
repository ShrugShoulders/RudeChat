"""ZNC: the /znc and /attach commands, importing networks, and what ``*status`` says. Mixed into ``RudeChatClient``."""
import asyncio
import configparser
import logging
import re
import time

from rudechat4.Client import rude_ircutil
from rudechat4.Util import config_store
from rudechat4.Util.background import spawn


class ZncLoginRefused(ConnectionError):
    """ZNC turned the login down. Trying again with the same settings won't help."""


class ZncMixin:
    """What is particular to a ZNC connection, apart from logging in and syncing."""

    ZNC_IMPORT_WAIT = 15  # seconds to wait for the whole ListNetworks answer
    ZNC_POLL_SECONDS = 60  # how often the state of the network and its channels is asked for
    ZNC_POLL_WAIT = 10     # seconds an answer to that may take, during which its table lines are not shown

    znc_on_irc = None  # Whether ZNC is connected to IRC for this network: True, False, or None when not known yet
    znc_noticed = False  # A ZNC was recognised on this connection and the user told
    _znc_poll = None  # The tables being read for the state poll, while one is waiting

    znc_selected_network = None  # The network ZNC said it picked, when the login named none

    _znc_import = None  # The ListNetworks table being read, while /znc import waits for it

    async def cmd_znc(self, args):
        """``/znc <command>`` goes to ``*status``, or to a module named first. ``/znc import`` adds the networks,
        ``/znc connectall`` connects them, and ``/znc on`` switches ZNC Connection on for a server that isn't set up."""
        sub = args[1].lower() if len(args) > 1 else ''
        if sub == 'on' and len(args) == 2:
            self.znc_switch_on()
            return
        if not self.znc_connection:
            self.show_text("This server does not use a ZNC connection. If it is a ZNC, type /znc on.\n")
            return
        if len(args) < 2:
            self.show_text("Usage: /znc <command>, for example /znc ListNetworks or /znc Connect. "
                           "/znc import adds a server for each of your ZNC networks (/znc import connect connects them too), "
                           "and /znc connectall connects every server on this ZNC account.\n")
            return
        if sub == 'import' and (len(args) == 2 or (len(args) == 3 and args[2].lower() == 'connect')):
            await self.znc_start_import(connect=len(args) == 3)
            return
        if sub == 'connectall' and len(args) == 2:
            spawn(self.znc_connect_all(), name="znc_connect_all", loop=self.loop)
            return
        if args[1].startswith('*') and len(args) > 2:
            target, text = args[1], rude_ircutil.text_after(args, 2)
        else:
            target, text = '*status', rude_ircutil.text_after(args, 1)
        if await self.send_user_message(f'PRIVMSG {target} :{text}'):
            # Only the first word is repeated, since what follows it may be a password.
            self.show_text(f"Sent {text.split()[0]} to {target}. The answer is in the {target} tab.\n")

    async def cmd_attach(self, args):
        """``/attach #channel``: bring back a channel that was detached."""
        channel = args[1] if len(args) > 1 else None
        if not channel or not self.znc_connection:
            self.show_text("You're either not connected to a ZNC or haven't provided a channel.\n")
            return
        was_detached = self.detached_channels
        self.detached_channels = [c for c in was_detached if self.casefold(c) != self.casefold(channel)]
        if not await self.join_channel(channel):  # To ZNC, joining a detached channel attaches it
            self.detached_channels = was_detached

    def znc_warn(self, text):
        line = f"\x0307ZNC:\x0F {text}\n"
        if self.is_displayed():
            self.show_text(line, store=False)
        self.add_server_message(line, in_view=self.is_displayed())

    def znc_status_line(self, message):
        """Read a line from ZNC's ``*status``: warn about the ones that mean nothing will work, note the network
        ZNC chose, and collect the table while an import is waiting. Returns True for a line that answers the
        state poll, which isn't shown."""
        if self._znc_import is not None:
            self.znc_read_table(message)
        text = self.plain(message).strip()
        if self.znc_poll_line(text):
            return True
        selected = re.match(r"Selecting network (\S+?)\. ", text)
        if selected:
            self.znc_selected_network = selected.group(1)
            if not (self.znc_network or '').strip():
                self.znc_warn(f"No ZNC Network is set for this server, so ZNC picked {selected.group(1)}. "
                              "Type /znc import to add a server for each of your networks.")
        elif re.match(r"Network .+ doesn't exist\.$", text):
            self.znc_warn(f"ZNC has no network called {self.znc_network}. Type /znc ListNetworks, then correct "
                          "ZNC Network in this server's settings.")
        elif text.startswith("You have no networks configured"):
            self.znc_warn("Your ZNC account has no networks. Add one with /znc AddNetwork <name>, then "
                          "/znc AddServer <address> +<port>.")
        elif text.startswith("You are currently disconnected from IRC"):
            self.znc_warn("ZNC is not connected to IRC for this network. Type /znc Connect.")
        elif text.startswith(("Disconnected from IRC (", "Disconnected from IRC. Reconnecting", "Cannot connect to IRC")):
            self.znc_warn(f"{text} You are still connected to ZNC.")
        return False

    async def znc_start_import(self, connect=False):
        request = {'borders': 0, 'names': [], 'connect': connect}
        self._znc_import = request
        if not await self.send_user_message('PRIVMSG *status :ListNetworks'):
            self._znc_import = None
            return
        self.show_text("Asking ZNC for your networks.\n")
        asyncio.get_running_loop().call_later(self.ZNC_IMPORT_WAIT, self.znc_import_expired, request)

    def znc_import_expired(self, request):
        if self._znc_import is request:
            self._znc_import = None
            self.znc_warn("No list of networks came back, so nothing was imported.")

    def znc_read_table(self, message):
        """One line of ListNetworks: a border, the header, a border, a row for each network, and a border."""
        request = self._znc_import
        text = self.plain(message).strip()
        if text == "No networks":
            self._znc_import = None
            self.znc_warn("ZNC has no networks to import.")
        elif text.startswith('+-'):
            request['borders'] += 1
            if request['borders'] == 3:
                self._znc_import = None
                self.znc_add_networks(request['names'], connect=request.get('connect', False))
        elif text.startswith('|') and request['borders'] == 2:
            name = text.strip('|').split('|')[0].strip()
            if name:
                request['names'].append(name)

    @staticmethod
    def znc_entry_name(network):
        """A server name for an imported network that no other server has."""
        base = re.sub(r'[\s\\/:*?"<>|]+', '-', network).strip('.-')[:40] or 'network'
        name, number = base, 1
        while rude_ircutil.server_name_problem(name) or config_store.find_server(name):
            number += 1
            name = f"{base}-znc" if number == 2 else f"{base}-znc{number}"
        return name

    @staticmethod
    def znc_account(parser):
        """What makes two server entries one ZNC account: the address, the port and the user."""
        return tuple(parser.get('IRC', option, fallback='').strip().lower() for option in ('server', 'port', 'znc_user'))

    def znc_add_networks(self, networks, connect=False):
        """Make a server entry, copied from this one, for each network that has none."""
        try:
            settings = config_store.read_file(self.config)
            if not settings.has_section('IRC'):
                self.znc_warn("This server has no saved settings to copy, so nothing was imported.")
                return

            account = self.znc_account
            mine = account(settings)
            have = {}  # network name -> the server entry that already connects to it
            for name in config_store.server_names():
                other = config_store.read_server_settings(name)
                if other.getboolean('IRC', 'znc_connection', fallback=False) and account(other) == mine:
                    network = other.get('IRC', 'znc_network', fallback='').strip().lower()
                    if network:
                        have[network] = name

            unsure = False
            if not settings.get('IRC', 'znc_network', fallback='').strip():
                current = networks[0] if len(networks) == 1 else self.znc_selected_network
                if current and current.lower() not in have:
                    settings.set('IRC', 'znc_network', current)
                    config_store.write_file(self.config, settings)
                    self.znc_network = current
                    have[current.lower()] = self.config
                    self.znc_warn(f"Set ZNC Network to {current} on {self.config}.")
                else:
                    unsure = True

            added = []
            for network in networks:
                if network.lower() in have:
                    continue
                entry = config_store.read_file(self.config)
                name = self.znc_entry_name(network)
                entry.set('IRC', 'server_name', name)
                entry.set('IRC', 'znc_network', network)
                entry.set('IRC', 'auto_join_channels', '')  # Those channels are on this network, not the new one
                config_store.write_file(name, entry)
                have[network.lower()] = name
                added.append(name)
        except (OSError, ValueError, configparser.Error) as e:
            logging.error(f"Error importing ZNC networks: {e}")
            self.znc_warn(f"Could not save the imported networks: {e}")
            return

        self.znc_warn(f"Added: {', '.join(added)}." if added else "Every network already has a server.")
        if unsure:
            self.znc_warn(f"{self.config} still has no ZNC Network, so it may double one of the others. "
                          "Set one in its settings, or delete it.")
        if added:
            self.gui.apply_server_settings()  # Loads the new servers and connects those set to auto-connect
        if connect:
            spawn(self.znc_connect_all(), name="znc_connect_all", loop=self.loop)
        elif added:
            self.znc_warn("Type /znc connectall to connect to all of them.")

    # --- connecting every network, and the state poll -------------------------------------------------------

    def znc_account_entries(self):
        """The names of the saved servers that log in to the same ZNC account as this one, this one first."""
        mine = self.znc_account(config_store.read_file(self.config))
        names = [self.config]
        for name in config_store.server_names():
            other = config_store.read_server_settings(name)
            if (name != self.config and other.getboolean('IRC', 'znc_connection', fallback=False)
                    and self.znc_account(other) == mine):
                names.append(name)
        return names

    async def znc_connect_all(self):
        """Load and connect every server on this ZNC account that isn't connected, one after the other."""
        try:
            names = self.znc_account_entries()
        except (OSError, ValueError, configparser.Error) as e:
            self.znc_warn(f"Could not read the saved servers: {e}")
            return
        started = []
        for name in names:
            _key, client = self.gui.find_client(name.lower(), name)
            if client is None:
                await self.gui.init_client_with_config(name, name)  # Connects too when it is set to auto-connect
                _key, client = self.gui.find_client(name.lower(), name)
            if client is None or client is self or client.is_connected or client.reconnecting or getattr(client, 'connecting', False):
                continue
            started.append(name)
            await self.gui.create_tasks(client, client.config)
        self.znc_warn(f"Connecting: {', '.join(started)}." if started else "Every server on this ZNC account is connected.")

    def znc_switch_on(self):
        """``/znc on``: turn ZNC Connection on for this server, as the settings window would, and say what is left."""
        if self.znc_connection:
            self.show_text("ZNC Connection is already on for this server.\n")
            return
        try:
            settings = config_store.read_file(self.config)
            if not settings.has_section('IRC'):
                raise ValueError("this server has no saved settings")
            settings.set('IRC', 'znc_connection', 'True')
            settings.set('IRC', 'sasl_enabled', 'False')  # The ZNC login does the authenticating, as in the settings window
            settings.set('IRC', 'use_nickserv_auth', 'False')
            config_store.write_file(self.config, settings)
        except (OSError, ValueError, configparser.Error) as e:
            self.znc_warn(f"Could not turn ZNC Connection on: {e}")
            return
        missing = [label for option, label in (('znc_user', 'ZNC Username'), ('znc_password', 'ZNC Password'))
                   if not settings.get('IRC', option, fallback='').strip()]
        todo = f"Fill in {' and '.join(missing)} in this server's settings, then type" if missing else "Type"
        self.znc_warn(f"ZNC Connection is on for {self.config}. {todo} /reconnect {self.server_name}. "
                      "With more than one network, set ZNC Network too.")

    def znc_detected(self):
        """The server listed a capability only a ZNC has, and ZNC Connection is off. Say so once per connection."""
        if self.znc_noticed or getattr(self, 'znc_connection', False):
            return
        self.znc_noticed = True
        self.znc_warn("This looks like a ZNC, but ZNC Connection is off for this server, so ZNC's login, replay and "
                      "networks aren't being used. Type /znc on to switch it on.")

    async def znc_poll_loop(self):
        """Every so often ask ZNC which of your networks are connected to IRC, and which channels are detached."""
        await asyncio.sleep(5)
        while True:
            try:
                if getattr(self, 'znc_connection', False) and self.is_connected and self.writer is not None:
                    await self.znc_poll()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"Error asking ZNC for its state: {e}")
            await asyncio.sleep(self.ZNC_POLL_SECONDS)

    async def znc_poll(self):
        self._znc_poll = {'expires': time.monotonic() + self.ZNC_POLL_WAIT, 'table': {'borders': 0, 'rows': []},
                          'networks': False, 'channels': False, 'summary': False}
        if await self.send_message('PRIVMSG *status :ListNetworks'):
            await self.send_message('PRIVMSG *status :ListChans')
        else:
            self._znc_poll = None

    def znc_poll_line(self, text):
        """Read a line of the answer to ``znc_poll``. True when it is one, so it isn't shown.

        The answer is two tables, ListNetworks and then ListChans, whose "Total:" line follows its last border.
        When nothing is defined ZNC says "No networks" or "There are no channels defined." instead of a table.
        """
        poll = self._znc_poll
        if poll is None:
            return False
        if time.monotonic() > poll['expires']:
            self._znc_poll = None
            return False
        table, taken = poll['table'], True
        if text.startswith('+-'):
            table['borders'] += 1
            if table['borders'] == 3:
                poll['table'] = {'borders': 0, 'rows': []}
                kind = self.znc_poll_table(table['rows'])
                if kind:
                    poll[kind] = True
                    poll['summary'] = poll['summary'] or kind == 'channels'  # Its "Total:" line is still to come
        elif text.startswith('|') and table['borders'] >= 1:
            table['rows'].append([cell.strip() for cell in text.strip('|').split('|')])
        elif text == "No networks":
            poll['networks'] = True
        elif text == "There are no channels defined.":
            poll['channels'] = True
            self.znc_set_detached([])
        elif poll['summary'] and text.startswith('Total:'):
            poll['summary'] = False
        else:
            taken = False
        if poll['networks'] and poll['channels'] and not poll['summary']:
            self._znc_poll = None
        return taken

    def znc_poll_table(self, rows):
        """Use a finished table. Returns ``'networks'`` or ``'channels'`` for the two it knows, else None."""
        if not rows:
            return None
        header = [cell.lower() for cell in rows[0]]
        if header[0] == 'network' and 'on irc' in header:
            states = {row[0].lower(): row[header.index('on irc')].lower() == 'yes' for row in rows[1:] if len(row) > 1}
            own = (self.znc_network or self.znc_selected_network or '').strip().lower()
            if not own and len(states) == 1:
                own = next(iter(states))
            self.znc_on_irc = states.get(own)
            return 'networks'
        if header[0] == 'index' and 'name' in header and 'status' in header:
            prefixes = ''.join(getattr(self, 'mode_values', None) or '~&@%+!.')
            name, status = header.index('name'), header.index('status')
            self.znc_set_detached([row[name].lstrip(prefixes) for row in rows[1:]
                                   if len(row) > max(name, status) and row[status].lower() == 'detached'])
            return 'channels'
        return None

    def znc_set_detached(self, names):
        """ZNC knows which channels are detached, whoever detached them, so its answer replaces the list."""
        self.detached_channels = list(names)
