"""ZNC: the /znc and /attach commands, importing networks, and what ``*status`` says. Mixed into ``RudeChatClient``."""
import asyncio
import configparser
import logging
import re

from rudechat4.Client import rude_ircutil
from rudechat4.Util import config_store


class ZncLoginRefused(ConnectionError):
    """ZNC turned the login down. Trying again with the same settings won't help."""


class ZncMixin:
    """What is particular to a ZNC connection, apart from logging in and syncing."""

    ZNC_IMPORT_WAIT = 15  # seconds to wait for the whole ListNetworks answer

    znc_selected_network = None  # The network ZNC said it picked, when the login named none

    _znc_import = None  # The ListNetworks table being read, while /znc import waits for it

    async def cmd_znc(self, args):
        """``/znc <command>`` goes to ``*status``, or to a module named first. ``/znc import`` adds the networks."""
        if not self.znc_connection:
            self.show_text("This server does not use a ZNC connection.\n")
            return
        if len(args) < 2:
            self.show_text("Usage: /znc <command>, for example /znc ListNetworks or /znc Connect. "
                           "/znc import adds a server for each of your ZNC networks.\n")
            return
        if len(args) == 2 and args[1].lower() == 'import':
            await self.znc_start_import()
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
        self.add_server_message(line)

    def znc_status_line(self, message):
        """Read a line from ZNC's ``*status``: warn about the ones that mean nothing will work, note the network
        ZNC chose, and collect the table while an import is waiting."""
        if self._znc_import is not None:
            self.znc_read_table(message)
        text = self.plain(message).strip()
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

    async def znc_start_import(self):
        request = {'borders': 0, 'names': []}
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
                self.znc_add_networks(request['names'])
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

    def znc_add_networks(self, networks):
        """Make a server entry, copied from this one, for each network that has none."""
        try:
            settings = config_store.read_file(self.config)
            if not settings.has_section('IRC'):
                self.znc_warn("This server has no saved settings to copy, so nothing was imported.")
                return

            def account(parser):
                return tuple(parser.get('IRC', option, fallback='').strip().lower()
                             for option in ('server', 'port', 'znc_user'))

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
