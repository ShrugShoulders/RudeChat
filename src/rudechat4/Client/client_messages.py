"""Showing and storing chat messages, nickname colours and user order. Mixed into ``RudeChatClient``."""
from datetime import datetime
import logging
import re

from PyQt6.QtGui import QColor

from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_common import _ansi_color_start
from rudechat4.Util import emoji_filter


class MessagesMixin:
    """Showing and storing chat messages, nickname colours and user order."""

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

    async def notify_user_if_mentioned(self, message, target, sender, timestamp, is_action=False, private=False):
        # Your own line (a bouncer can replay it) is never a mention, even when it holds a highlight word.
        if self.is_own_nick(sender):
            return
        # Same test the highlighting uses, so a channel never lights up without a /mentions entry.
        if not self.is_it_a_mention(message):
            # A private message is for you whether or not it says your nick, so it still gets a sound and a popup.
            if private and self.notify_private_messages and not self.is_own_nick(sender):
                await self.notify_user_of_private_message(sender, message, is_action)
            return

        said = f'* {sender}' if is_action else f'<{sender}>'
        self.mentions.setdefault(target, []).append(self.chat_line(sender, f'{timestamp} {said} {message}'))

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
                self.whois_requested.add(self.casefold(sender))
                await self.send_message(f'WHOIS {sender}')
                self.whois_executed.add(sender)
            return target
        else:
            return target

    async def handle_znc_status_message(self, target, sender, message, mode_symbol, timestamp):
        """Show a ``*status`` message. ``prepare_direct_message``, the caller, has already saved it."""
        if self.log_on:
            logging.info(f"handle_znc_status_message variables: Target: {target} / Sender: {sender} / Message: {message} / Mode symbol: {mode_symbol}")
        try:
            smessage = message.lower()

            if "disconnected" in smessage:
                self.away_notify = False
                self.extended_join = False
                self.account_notify = False

            elif sender != self.current_channel and self.server_name in self.gui.popped_out_channels and sender not in self.gui.popped_out_channels[self.server_name]:
                user_mention = self.is_it_a_mention(message)
                if not user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)
                elif user_mention:
                    self.highlight_channel_if_not_current(target, sender, user_mention)

            else:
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
        self.link_line(self.nickname, self.history_for(target)[-1])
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
            if tokens.tags and tokens.tags.get('+draft/reply'):
                message = self.reply_prefix(target, tokens.tags['+draft/reply']) + message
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
            message_list.append(self.chat_line(sender, f"{timestamp}<{mode_symbol}{colored_name}> {gmessage}\n"))
        elif self.use_time_stamp == False:
            message_list.append(self.chat_line(sender, f"<{mode_symbol}{colored_name}> {gmessage}\n"))
        if message_list:
            self.link_line(sender, message_list[-1])

    highlight_words = ''   # The user's own alert words for this server, comma separated

    def has_highlight_word(self, text):
        """True when one of ``highlight_words`` is in the text as a whole word or phrase, ignoring case."""
        words = [word.strip() for word in (self.highlight_words or '').split(',') if word.strip()]
        return bool(words) and re.search(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)",
                                         text, re.IGNORECASE) is not None

    def is_it_a_mention(self, message):
        """True if the message contains our nickname as a whole nick, or a highlight word, ignoring case.

        This is the one mention test. Highlighting and /mentions both use it, so they agree.
        'Bob' matches 'Bob: hi' but not 'Bobby'. IRC nicks can hold [ ] \\ ` ^ { | } - and _,
        so those count as part of a nick and \\b isn't used.
        """
        plain = rude_ircutil.strip_formatting(message)
        if self.has_highlight_word(plain):
            return True
        if not self.nickname:
            return False
        nick_chars = r"A-Za-z0-9_\-\[\]\\`^{|}"
        pattern = rf"(?<![{nick_chars}]){re.escape(self.nickname)}(?![{nick_chars}])"
        # A colour code ends in digits, which would otherwise read as the start of the nick after it.
        return re.search(pattern, plain, re.IGNORECASE) is not None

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
                            if current_bg != self.mention_note_color:  # A mention stays marked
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
