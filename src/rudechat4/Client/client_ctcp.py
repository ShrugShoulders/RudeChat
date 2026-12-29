"""CTCP requests and replies, and the notices and server lines that go with them. Mixed into ``RudeChatClient``."""
from datetime import datetime
import logging
import time

import pytz

from rudechat4 import __version__
from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_common import _pop_out_context


class CtcpMixin:
    """CTCP requests and replies, and the notices and server lines that go with them."""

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
                                await self.send_message(f'NOTICE {sender} :\x01VERSION RudeChat{__version__}\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "MOO" | "moo":
                            if tokens.command == "PRIVMSG":
                                await self.send_message(f'NOTICE {sender} :\x01MoooOOO! Hi Cow!! RudeChat{__version__}\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "PING" | "ping":
                            if tokens.command == "PRIVMSG":
                                # A PING reply returns the asker's argument unchanged, so they can time the trip.
                                reply = f'PING {ctcp_content}' if ctcp_content else 'PING'
                                await self.send_message(f'NOTICE {sender} :\x01{reply}\x01')
                                self.add_server_message(f"CTCP: {sender} {target}: {ctcp_command}\n")
                        case "FINGER" | "finger":
                            if tokens.command == "PRIVMSG":
                                await self.send_message(f'NOTICE {sender} :\x01FINGER: {self.nickname} {self.server_name} RudeChat{__version__}\x01')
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

    def server_tab_on_screen(self):
        """True while the chat view is showing this server's tab. ``current_channel`` is None only then."""
        return self.is_displayed() and self.current_channel is None and not getattr(self.gui, 'showing_startup', False)

    def add_server_message(self, data, in_view=False):
        """A line about the connection or the server. It is kept in the server tab, and drawn at once when that tab
        is on screen. ``in_view`` says the caller also writes it with ``show_text``, which must not draw it twice."""
        data = data if data.endswith("\n") else data + "\n"
        self.add_to_server_tab(data)
        drawn_by_show_text = in_view and not self.registering and _pop_out_context.get() is None
        if self.server_tab_on_screen() and not drawn_by_show_text:
            self.gui.insert_text_widget(data)
        self.highlight_server(server_activity=True)

    def show_server_alert(self, message):
        """A server line that changes whether you can chat, such as a disconnect: in the chat and in the server tab."""
        self.add_server_message(message, in_view=True)
        self.show_text(message, store=False)

    async def handle_action_ctcp(self, timestamp, sender, target, ctcp_content, when=None):
        """Show and store a ``/me`` line, in the channel it was sent to or in the private chat with the sender."""
        # Same routing as a normal message: drop a status prefix such as the @ in @#channel, and
        # file a message sent to you under the sender's name, since that is the tab for the chat.
        target = rude_ircutil.strip_statusmsg(target, self.statusmsg, self.chantypes)
        private = self.is_direct_message(target)
        if private:
            sender = self.dm_name(sender)
            await self.ensure_dm_tab(sender)
            target = sender

        ctcp_content = ctcp_content or ""  # A bare /me has no text
        mentioned = not self.is_own_nick(sender) and self.is_it_a_mention(ctcp_content)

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

            self.channel_messages[self.server][target].append(self.chat_line(sender, action_message))
            self.link_line(sender, action_message)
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

            elif target != self.current_channel:
                self.highlight_channel_if_not_current(target, sender, mentioned)
        except Exception as e:
            logging.error(f"Exception in handle_action_ctcp: {e}")

        if mentioned or (private and not self.is_own_nick(sender)):
            await self.notify_user_if_mentioned(ctcp_content, target, sender, timestamp, is_action=True, private=private)

    async def send_ctcp_request(self, target_nick, ctcp_command):
        """Sends a CTCP request to a target."""
        ctcp_message = f"\x01{ctcp_command.upper()}\x01"
        await self.send_message(f'PRIVMSG {target_nick} :{ctcp_message}')

    async def ping_server(self, show_reply=False):
        """PING the server and time the PONG. The keep-alive calls this every minute and shows nothing; a typed
        ``/ping`` passes ``show_reply`` so the user sees the answer."""
        # The server sends the token back in its PONG, so only the reply to this ping stops the clock.
        self.ping_token = f'rc{time.monotonic_ns()}'
        self.ping_start_time = time.monotonic()
        self.ping_reply_shown = show_reply

        await self.send_message(f'PING {self.ping_token}')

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
