"""The slash commands and their help. Mixed into ``RudeChatClient``."""
from datetime import datetime
import logging
import os

from rudechat4.Client import rude_ircutil, rude_sasl
from rudechat4.Client.client_common import _pop_out_context
from rudechat4.Client.rude_mock import RudeMock
from rudechat4.Util import shortcuts


class CommandsMixin:
    """The slash commands and their help."""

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
                "/reply <text> - Replies to the last message from someone else in this tab. /reply alone drops a reply you started from the right-click menu",
                "/react <emoji> [nick] - Reacts to the last message in this tab, or the last one from nick. /unreact takes it back",
                "/delete [reason] - Deletes your last message in this tab, where the server allows it",
                "/deletefrom <nick> [reason] - Deletes the last message from nick, for channel operators",
                "/scrollback [count] - Loads older lines for this tab from the server (chathistory)",
                "/chathistory <latest|before|after|around|between|targets> ... - The server's CHATHISTORY for this tab. Type it with no arguments for the forms",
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
                "/ignore - Shows your ignore list. /ignore <nickname> ignores that user's hostmask, or give a nick!user@host mask",
                "/unignore <nickname or nick!user@host> - Stops ignoring a user, or removes a mask",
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
                "/<anything else> - A command RudeChat doesn't have is sent to the server as typed, so /cs help and /ns info work on networks that have those aliases",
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
                "/attach - Brings a detached channel back Example: /attach #channel",
                "/znc <command> - Sends a command to ZNC's *status, for example /znc ListNetworks or /znc Connect",
                "/znc import [connect] - Adds a server for each network on your ZNC account, and connects them with connect",
                "/znc connectall - Connects every server on this ZNC account",
                "/znc on - Turns ZNC Connection on for a server that is a ZNC",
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
                "/split <channel> - Shows a channel or chat in a pane beside the main chat. /unsplit [channel] closes it, or every pane",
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

            # Written every time: the old text has just been removed, whether or not the tab is open.
            help_lines = self.history_for(help_channel)
            for category, commands in categories.items():
                help_lines.append(f"{category}:\n")
                for cmd in commands:
                    help_lines.append(f"{cmd}\n")

            self.gui.channel_topics.setdefault(self.server_name, {})[help_channel] = "HELP"

            # Update the GUI
            self.gui.insert_and_scroll()
        except Exception as e:
            logging.error(f"Exception in help: {e}")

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
                    for piece in self.text_pieces(channel, message):
                        if not await self.send_user_message(f"PRIVMSG {channel} :{piece}"):
                            return
                    await self.register_user_activity()
                    window = None
                    if self.local_echo():  # Otherwise the server's echo shows, stores and logs it
                        folded = self.casefold(channel)
                        tab = next((name for name in self.joined_channels if self.casefold(name) == folded), channel)
                        await self.append_to_channel_history(tab, message, mode_symbol, is_action=False)
                        self.log_message(self.server_name, tab, self.nickname, message, is_sent=True)
                        window = self.pop_out_window(tab)
                    self.show_text(f"Message Sent To: {channel}\n")
                    if window is not None:
                        window.insert_text(f"{timestamp} <{mode_symbol}{colored_sender}> {message}".lstrip(" "))
                    elif self.local_echo() and channel == self.current_channel:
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

        nickname = self.dm_name(nickname)  # The open chat's own spelling: nicknames ignore capitals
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
            count, lines = rude_ircutil.search_lines(self.visible_lines(history.get(channel, [])), text, limit=None)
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
        self.show_text(f"Kicked {user} from {channel}" + (f" for {reason}\n" if reason else "\n"))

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
            if not line.strip():
                continue  # A blank line of art would be a PRIVMSG with no text, which the server refuses
            if not await self.send_user_message(f'PRIVMSG {selected_channel} :{formatted_message.rstrip(chr(10))}'):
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
        action_message = rude_ircutil.text_after(args, 1)
        escaped_input = self.escape_color_codes(action_message)

        pieces = self.text_pieces(channel, escaped_input, overhead=9)  # \x01ACTION  and the closing \x01
        for number, piece in enumerate(pieces):
            if number:
                await self.pace(0.7)
            if not await self.send_me_piece(channel, piece):
                return
        await self.register_user_activity()

    async def send_me_piece(self, channel, escaped_input):
        """Send one piece of a ``/me`` and, when the server won't echo it, show and store it. False if it wasn't sent."""
        colored_sender = self.ansi_color_nickname(self.nickname)
        formatted_message = f"* {colored_sender} {escaped_input}"
        if channel.startswith("="):
            if not await self.send_dcc_chat_line(channel, escaped_input, action=True):
                return False
        elif not await self.send_user_message(f'PRIVMSG {channel} :\x01ACTION {escaped_input}\x01'):
            return False

        if not self.local_echo() and not channel.startswith("="):
            return True  # The server sends the line back, and show_own_message draws it.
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
        return True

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
            for message in self.visible_lines(messages):
                mention_message = self.chat_line('', f" - {message}\n")
                mention_message.source = getattr(message, 'source', '')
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
        for piece in self.text_pieces(target, message):
            if not await self.send_user_message(f'NOTICE {target} :{piece}'):
                return
        await self.register_user_activity()
        self.show_text(f"Sent NOTICE to {target}: {self.visible_text(target, message)}\n")

    async def cmd_query(self, args, timestamp):
        modes_to_strip = ''.join(self.mode_values)
        if len(args) < 2:
            self.show_text(f"Error: Please provide a nickname for the query command.\n")
            return

        nickname = args[1]
        message = rude_ircutil.text_after(args, 2)

        # Remove @ and + symbols from the nickname
        nickname = self.dm_name(nickname.lstrip(modes_to_strip))

        if nickname.startswith(tuple(self.chantypes)):
            self.show_text(f"{nickname} is a channel, not a nickname.\n")
            return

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
