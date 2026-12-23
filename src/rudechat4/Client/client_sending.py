"""Writing lines to the server, and keeping secrets out of what is shown or logged. Mixed into ``RudeChatClient``."""
import asyncio
import logging
import ssl

from rudechat4.Client import rude_ircutil, rude_ircv3, rude_sasl
from rudechat4.Util.rude_formatter import escape_color_codes


class SendingMixin:
    """Writing lines to the server, and keeping secrets out of what is shown or logged."""

    async def send_message(self, message, tags=None):
        """Write one line to the server. ``tags`` is a dict of message tags to put in front of it.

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
            # One call is one line. A CR, LF or NUL inside it would end the line early and send the rest as another command.
            message = message.replace('\r', ' ').replace('\n', ' ').replace('\0', '')
            self.writer.write(f'{rude_ircv3.tag_prefix(tags)}{message}\r\n'.encode('UTF-8'))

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

    async def send_user_message(self, message, tags=None):
        """Send a line the user typed. On failure, tell them and flag it so the GUI keeps their text.

            Returns:
                True if the line was sent. False if not; the caller must then skip any
                chat echo, history save and log entry for the line.
        """
        self.send_limiter.configure(*self.limiter_settings())
        if not await self.send_limiter.acquire():
            return False  # Cancelled with /cancel while it waited. The line is dropped, and the text is not put back.
        tags = {**(self.label_for_send(message) or {}), **(tags or {})}
        if await (self.send_message(message, tags=tags) if tags else self.send_message(message)):
            return True
        self.user_send_failed = True
        if self.writer is None:
            self.show_text("Not connected. Message not sent.\n", store=False)
        return False

    def text_pieces(self, target, text, overhead=0):
        """``text`` cut into the pieces one line to ``target`` can carry, at most ``text_byte_limit`` bytes each.
        ``overhead`` is what the caller wraps around each piece (a CTCP ACTION adds 9 bytes). Never empty."""
        return rude_ircutil.split_by_bytes(text, self.text_byte_limit(target) - overhead) or [text]

    def visible_text(self, target, text):
        """``text`` for the screen, or ``<hidden>`` when it goes to services or a ZNC module, where a password is typed."""
        line = f"PRIVMSG {target} :{text}"
        return text if self.hide_secrets(line) == line else "<hidden>"

    def is_valid_channel(self, channel):
        return any(channel.startswith(prefix) for prefix in self.chantypes)

    # Commands whose arguments are a password, and the nicknames of services that are sent one.
    _SECRET_COMMANDS = frozenset({'PASS', 'OPER', 'NS', 'NICKSERV', 'CS', 'CHANSERV', 'IDENTIFY', 'AUTH', 'LOGIN', 'REGISTER'})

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

    async def send_message_chunks(self, message_chunks, channel, timestamp):
        reply_tags = None if channel.startswith("=") else self.take_reply_tags(channel)   # A reply waiting for this tab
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
                    else:
                        tags, reply_tags = reply_tags, None   # Only the first line is the reply
                        sent = await (self.send_user_message(f'PRIVMSG {channel} :{styled_line}', tags=tags) if tags
                                      else self.send_user_message(f'PRIVMSG {channel} :{styled_line}'))
                        if not sent:
                            return
                        self.typing_message_sent()
                        if tags and self.local_echo():
                            styled_line = self.reply_prefix(channel, tags.get('+draft/reply')) + styled_line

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

    def is_secret_line(self, target, text):
        """True for a line that holds a password: one to a services bot or a ZNC module. Such a line is not kept
        in the history or the chat log, whether or not the server echoes it back."""
        line = f"PRIVMSG {target} :{text}"
        return self.hide_secrets(line) != line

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

    def format_message(self, line, current_time):
        # Process the whole string and escape color codes
        processed_line = self.escape_color_codes(line)

        # Add current time and nickname to the message
        formatted_message = f'{processed_line}\n'

        return formatted_message

    def escape_color_codes(self, line):
        return escape_color_codes(line)
