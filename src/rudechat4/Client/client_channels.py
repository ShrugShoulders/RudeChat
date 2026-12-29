"""Joining and leaving channels, DM tabs, and the lists shown beside the chat. Mixed into ``RudeChatClient``."""
import asyncio
import logging
import os
import time
import unicodedata

from PyQt6.QtGui import QColor

from rudechat4.Client.client_common import _pop_out_context
from rudechat4.Client import rude_ircutil
from rudechat4.Util import config_store
from rudechat4.Util.atomic_write import open_private
from rudechat4.Util.background import spawn
from rudechat4.global_variables import G_CONFIG_DIR


class ChannelMixin:
    """Joining and leaving channels, DM tabs, and the lists shown beside the chat."""

    async def join_then_show(self, channel, key=None, switch=True):
        """What /join does: join, then show the channel. Its WHO is sent once it is on screen. Callers that already hold a channel name use this
        and not ``command_parser("/join ...")``, which would split the name on any whitespace inside it.

        With ``switch`` the channel is shown once the server confirms the join, if that server is still on screen.
        An invite that joins by itself passes False, so it doesn't take the view from what you are reading.
        """
        if await self.join_channel(channel, key):
            if switch:
                self.switch_on_join.add(self.casefold(channel))
            self.gui.update_channel_label()

    def cmd_split(self, args):
        """/split <channel or nick>: show a joined channel or an open chat in a pane beside the main chat."""
        if len(args) != 2:
            self.show_text("Usage: /split <channel>\n")
            return
        name = next((name for name in self.joined_channels if self.casefold(name) == self.casefold(args[1])), None)
        if name is None:
            self.show_text(f"You are not in {args[1]}, so it can't be shown in a pane.\n")
            return
        if self.gui.irc_client is not self:
            self.show_text("Select this server first, then use /split.\n")
            return
        if (self.server_name, name) in self.gui.pop_out_windows:
            self.show_text(f"{name} is already in its own window or pane.\n")
            return
        self.gui.open_split_pane(name)

    def cmd_unsplit(self, args):
        """/unsplit [channel]: close one pane, or every pane of this server, and show the chat in the main view again."""
        if self.gui.irc_client is not self:
            self.show_text("Select this server first, then use /unsplit.\n")
            return
        if self.gui.close_split_panes(args[1] if len(args) > 1 else None) == 0:
            self.show_text("There is no pane to close.\n")

    RECENT_SPEAKERS = 50

    def note_speaker(self, channel, nickname):
        """Remember who spoke last in a channel, so Tab offers them first."""
        if getattr(self, "recent_speakers", None) is None:
            self.recent_speakers = {}
        names = self.recent_speakers.setdefault(self.casefold(channel), [])
        folded = self.casefold(nickname)
        names[:] = [nickname] + [name for name in names if self.casefold(name) != folded]
        del names[self.RECENT_SPEAKERS:]

    def change_auto_join(self, channel, add, key=None):
        """Add ``channel`` to this server's ``auto_join_channels`` in the settings, or take it out (``add`` False).

        A channel is matched in any spelling and a key is kept with it. A ZNC connection keeps its own channels,
        so nothing is saved for it. A failed save is logged and does not stop the join or the part.
        """
        if self.znc_connection:
            return
        try:
            settings = config_store.read_file(self.config)
            if not settings.has_section('IRC'):
                return
            entries = self._parse_channel_list(settings.get('IRC', 'auto_join_channels', fallback=''))
            folded = self.casefold(channel)
            listed = [entry for entry in entries if self.casefold(rude_ircutil.split_channel_key(entry)[0]) == folded]
            if add:
                if listed:
                    return
                entries.append(f"{channel} {key}" if key else channel)
            else:
                if not listed:
                    return
                entries = [entry for entry in entries if entry not in listed]
            settings.set('IRC', 'auto_join_channels', ','.join(entries))
            config_store.write_file(self.config, settings)
            self.auto_join_channels = entries
        except Exception as e:
            logging.error(f"Could not update the auto join list for {channel}: {e}")

    def remember_channel(self, channel, key=None):
        """A channel you joined by hand goes on the auto join list once the server confirms the join, not before:
        a channel it refuses (invite only, banned, wrong key) is never saved."""
        if channel in self.joined_channels:
            if getattr(self, 'save_on_join', None) is None:
                self.save_on_join = {}
            self.save_on_join[self.casefold(channel)] = (channel, key)

    def save_confirmed_channel(self, channel):
        """Our own JOIN arrived. Save the channel if it was asked for with /join."""
        pending = getattr(self, 'save_on_join', None) or {}
        entry = pending.pop(self.casefold(channel), None)
        if entry:
            self.change_auto_join(entry[0], True, entry[1])

    def forget_saved_channel(self, channel):
        """Take a channel you left out of the auto join list, so it isn't joined again on the next connect."""
        if channel.startswith(tuple(self.chantypes)):
            self.change_auto_join(channel, False)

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

    def switch_to_joined(self, channel):
        """Our own JOIN arrived for a channel we asked to join. Show it, unless the user has moved to another server."""
        self.reselect_previous(channel)   # The tab that was selected before a reconnect
        folded = self.casefold(channel)
        if folded not in self.switch_on_join:
            return
        self.switch_on_join.discard(folded)
        if self.is_displayed() and channel in self.joined_channels:
            self.gui.force_click(channel)

    def confirm_join_key(self, channel):
        """Our own JOIN arrived, so the key sent with it was right. Keep it for a rejoin."""
        folded = self.casefold(channel)
        key = self.pending_join_keys.pop(folded, None)
        if key:
            self.channel_keys[folded] = key
        self.save_confirmed_channel(channel)

    async def detach_channel(self, channel):
        folded = self.casefold(channel)
        channel = next((name for name in self.joined_channels if self.casefold(name) == folded), None)
        if channel is not None:
            self.detached_channels.append(channel)
            self.joined_channels.remove(channel)
            # Who is there may change while it is detached, so it is asked again when shown
            if channel in self.cap_who_for_chan:
                self.cap_who_for_chan.remove(channel)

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

    kicked_from = frozenset()  # Channels we have been kicked from. Only matters while not joined again.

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
        folded = self.casefold(channel)
        if folded in self.kicked_from and not any(self.casefold(name) == folded for name in self.joined_channels):
            self.show_text(f"You were kicked from {channel}. Not sent. Type /join {channel} to go back.\n", store=False)
            self.user_send_failed = True  # The text goes back in the box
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
        elif self.is_displayed() and not self.registering:
            self.gui.insert_text_widget(message)
        elif store:
            self.add_server_message(message if message.endswith("\n") else message + "\n")

    def announce_connected(self):
        """Say ``<server>: Connected`` once registration is done. Nothing on screen is cleared or replaced.

        While the chat view is still the start-up screen the line goes there, for any server, under the splash art.

        The line is also kept in the server's tab, so it is there when you pick the server later.
        """
        self.registering = False
        message = f"{self.server_name}: Connected\n"
        logging.info(f"{self.server_name}: Connected. On the start-up screen: {self.gui.showing_startup}. Selected: {self.is_displayed()}.")
        self.add_to_server_tab(message)
        if self.gui.showing_startup:
            self.gui.insert_text_widget(message)  # Every server's line goes under the splash, whichever is selected
        else:
            self.show_text(message, store=False)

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

    whois_askers = None  # Folded nick -> the pop-out or pane that asked for its WHOIS

    def note_whois_request(self, nickname, window=None):
        """Mark a WHOIS as asked for, so its reply is shown. A pop-out or pane that asked sees it there too."""
        if self.whois_askers is None:
            self.whois_askers = {}
        context = _pop_out_context.get()
        window = window or (context[1] if context else None)
        key = self.casefold(nickname)
        self.whois_requested.add(key)
        if window is None:
            self.whois_askers.pop(key, None)
        else:
            self.whois_askers[key] = window

    def show_whois_to_asker(self, nickname, whois_response):
        window = (self.whois_askers or {}).pop(self.casefold(nickname), None)
        if window is not None and any(ui is window for _, ui in self.gui.pop_out_windows.values()):  # Still open
            window.insert_text(whois_response.rstrip("\n"))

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
        self.forget_channel_state(channel)  # So it is asked about with WHO again after a rejoin
        self.kicked_from = self.kicked_from | {self.casefold(channel)}  # It may stay on screen: nothing is sent to it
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
        """Take a kicked channel out of the lists, and schedule the rejoin.

        The wait runs in its own task (``rejoin_after``), never here: the receive loop awaits the KICK handler, so
        a wait here would leave every other line from this server, PING included, unread for up to 15 seconds.
        """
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
        name = f"rejoin:{key}"
        old = self.tasks.get(name)
        if old is not None and not old.done():
            old.cancel()
        task = spawn(self.rejoin_after(channel, delay), name=name)
        self.tasks[name] = task
        task.add_done_callback(lambda done, name=name: self.tasks.get(name) is done and self.tasks.pop(name, None))

    async def rejoin_after(self, channel, delay):
        """Join ``channel`` again once ``delay`` seconds have passed, unless that no longer makes sense."""
        await asyncio.sleep(delay)
        key = self.casefold(channel)
        if self.writer is None or any(self.casefold(name) == key for name in self.joined_channels):
            return  # Disconnected meanwhile, or the user has already joined again.
        await self.join_channel(channel)

    def cancel_rejoins(self):
        """Forget the rejoins that are waiting. A new connection joins its own channels."""
        for name, task in list(self.tasks.items()):
            if name.startswith("rejoin:"):
                task.cancel()
                self.tasks.pop(name, None)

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

        self.keep_view_after_closing(nickname)

        # Display a message indicating the DM was closed
        self.show_text(f"Private message with {nickname} closed.\n")

    def keep_view_after_closing(self, closed):
        """Move to the first tab only if ``closed`` was the one being read; otherwise keep its row selected."""
        if not self.is_displayed():
            return
        current = self.current_channel or ""
        if self.casefold(current) == self.casefold(closed):
            self.gui.force_click()
            return
        rows = self.gui.channel_selector_list
        for index in range(rows.count()):
            if rows.item(index).text() == current:
                rows.setCurrentRow(index)
                break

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
            self.pending_parts.append(self.casefold(channel))

        self.forget_saved_channel(channel)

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
                    self.keep_view_after_closing(channel)
                except Exception as e:
                    logging.error(f"Exception in leave_channel: {e}")
