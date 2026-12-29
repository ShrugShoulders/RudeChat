"""Handlers for what users and the server do: JOIN, PART, MODE, PRIVMSG and the rest. Mixed into ``RudeChatClient``."""
from rudechat4.Util.digits import is_digits
import logging
import os
import re
import time

from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_common import _mention_regex
from rudechat4.Util.background import spawn
from rudechat4.global_variables import G_CONFIG_DIR

OWN_PING_TOKEN = re.compile(r'rc\d+')   # What ``ping_server`` sends, so its PONG can be told from any other


class EventsMixin:
    """Handlers for what users and the server do: JOIN, PART, MODE, PRIVMSG and the rest."""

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
        symbols = ''.join(self.mode_values)
        channels = ", ".join(channel for channel, users in self.channel_users.items()
                             if any(user.lstrip(symbols) == nickname for user in users))
        details = self.who_user_data.get(nickname)
        if details:
            # A WHO for one nickname names one channel at most, so the channel lists say more
            return {**details, "shared-channels": channels} if channels else details
        userhost = self.user_hostmasks.get(nickname)
        if userhost is None:
            return None
        return {"nickname": nickname, "username": userhost[0], "host": userhost[1],
                "shared-channels": channels, "account": self.account_cache.get(nickname, ""),
                "who_message": self.user_realnames.get(nickname, "")}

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
            self.user_realnames[nickname] = realname
            details = self.who_user_data.get(nickname)
            if details:
                # A WHO reply carries the hop count before the real name. Keep it.
                hops = re.match(r'\d+ ', details.get('who_message', ''))
                details['who_message'] = (hops.group(0) if hops else '') + realname
            logging.info(f"{self.server_name}: {nickname} set the real name to {realname}")
        except Exception as e:
            logging.error(f"Error in prtcl_SETNAME: {e}")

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
                await self.join_then_show(channel, switch=False)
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
        return int(value) if is_digits(value) else 0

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
        if not rude_ircutil.has_params(tokens, 1):
            return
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
        if not rude_ircutil.has_params(tokens, 1):
            return
        for nick in tokens.params[-1].split(','):
            nick = nick.strip()
            if nick and self.friends.is_online(nick):
                self.friends.mark_offline(nick)
                self.show_text(f"{nick} is offline\n")

    def prtcl_monitor_full(self, tokens):
        """734: the list is full. The server did not add these nicknames."""
        if not rude_ircutil.has_params(tokens, 2):
            return
        refused = tokens.params[2] if len(tokens.params) > 3 else ""
        for nick in refused.split(','):
            if self.monitored:
                self.monitored.pop(self.casefold(nick), None)
        self.show_text(f"The server's watch list is full ({tokens.params[1]}). Not watching: {refused}\n")

    def event_stamp(self, tokens=None, when=None):
        """The time to put before a join, part, kick, quit, nick or mode line, or "" with time stamps off.
        It is the server's time for ``tokens`` when the server gave one, else now."""
        if not getattr(self, 'use_time_stamp', False):
            return ''
        if when is None:
            when = self.message_time(tokens) if tokens is not None else datetime.now()
        return self.history_stamp(when)

    def post_channel_event(self, channel, message):
        """Put an event line in the channel's history, and in the chat view or pop-out if it is showing the channel."""
        self.channel_messages.setdefault(self.server, {}).setdefault(channel, []).append(message)
        popped_out = self.gui.popped_out_channels.get(self.server_name, [])
        if channel in popped_out:
            self.pipe_mode_to_pop_out(message, channel)
        elif channel == self.current_channel and self.gui.irc_client == self:
            self.show_text(message, store=False)

    def announce_own_join(self, channel, user_mask, colored_sender, tokens=None):
        """Show and log our own join. Unlike other people's, it is not hidden by ``show_join_part_quit_nick``.

        The line goes into the channel's history, so it is there whenever the channel is opened, and into the
        chat view or pop-out when that is showing the channel now.
        """
        who = user_mask if self.show_full_hostmask else colored_sender
        self.post_channel_event(channel, f"{self.event_stamp(tokens)}\x0312(→)\x0F {who} has joined channel {channel}\n")
        self.log_event(self.server_name, channel, f"{self.nickname} has joined channel {channel}")

    def announce_own_quit(self, reason):
        """Show and log our own quit in every channel we are in, however ``show_join_part_quit_nick`` is set."""
        reason = reason or "No reason"
        prefixes = tuple(self.chantypes)
        for channel in list(self.joined_channels):
            if not channel.startswith(prefixes):
                continue
            who = self.nickname if self.show_full_hostmask else self.ansi_color_nickname(self.nickname)
            self.post_channel_event(channel, f"{self.event_stamp()}\x0304(←)\x0F {who} has quit: {reason}\n")
            self.log_event(self.server_name, channel, f"{self.nickname} has quit: {reason}")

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
                if param_len > 2:
                    self.user_realnames[user_info] = tokens.params[2]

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
                self.announce_own_join(channel, user_mask, colored_sender, tokens)
                if self.znc_connection:
                    self.join_znc_channel(tokens)
                self.schedule_history(channel)   # chathistory: what was said while we were away
                self.switch_to_joined(channel)
                return

            if self.show_full_hostmask == True:
                join_message = f"{self.event_stamp(tokens)}\x0312(→)\x0F {user_mask} has joined channel {channel}\n"
            elif self.show_full_hostmask == False:
                join_message = f"{self.event_stamp(tokens)}\x0312(→)\x0F {colored_sender} has joined channel {channel}\n"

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
            kick_message_content = f"{self.event_stamp(tokens)}\x0304(←)\x0F {colored_sender} has been kicked from {channel} by {tokens.hostmask.nickname} ({reason})\n"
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
                log_message = f"{self.event_stamp(tokens)}{color_code} {message.strip()}\n"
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
                if self.line_sources is not None:
                    self.line_sources[self.casefold(new_nick)] = f"{new_nick}!{userhost[0]}@{userhost[1]}"
            if old_nick in self.away_users_dict:  # Still away under the new nick
                self.away_users_dict[new_nick] = self.away_users_dict.pop(old_nick)
            # What WHO told us is about the person, so it follows them. Left under the old nick it
            # would be taken for whoever uses that nick next.
            who_data = self.who_user_data.pop(old_nick, None)
            if who_data is not None:
                who_data['nickname'] = new_nick
                self.who_user_data[new_nick] = who_data
            realname = self.user_realnames.pop(old_nick, None)
            if realname is not None:
                self.user_realnames[new_nick] = realname
            account = self.account_cache.pop(old_nick, None)  # A new nick doesn't change who is logged in.
            if account:
                self.account_cache[new_nick] = account
            self.update_nickname_colors(nick_data, NICK=True)
            message = f"{self.event_stamp(tokens)}\x0307(⟳)\x0F {old_nick} has changed their nickname to {new_nick}\n"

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
                            self.channel_messages[self.server][channel].append(message)

                        # Insert message into the text widget only if this is the current channel
                        if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                            if self.show_join_part_quit_nick:
                                self.show_text(message, store=False)
                        if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                            if self.show_join_part_quit_nick:
                                self.pipe_mode_to_pop_out(message, channel)

                        break

            self.prtcl_NICK_dm_helper(new_nick, old_nick, tokens)

            # If the old nickname is the same as the client's current nickname, update the client state
            if old_nick == self.nickname:
                await self.change_nickname(new_nick, is_from_token=True)

        except Exception as e:
            logging.error(f"Error in handle_nick: {e}")

    def prtcl_NICK_dm_helper(self, new_nick, old_nick, tokens=None):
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

            showing = self.current_channel in (old_name, new_name) and self.is_displayed()
            if merge:  # Two chats become one, so the old one's window or pane goes
                window = getattr(self.gui, "pop_out_windows", {}).get((self.server_name, old_name))
                if window and (self.server_name, new_name) in self.gui.pop_out_windows:
                    window[1].pop_in_window()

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
            self.move_chat_state(old_name, new_name)
            if self.show_join_part_quit_nick and old_nick != new_nick:
                self.history_for(new_name).append(f"{self.event_stamp(tokens)}\x0307(⟳)\x0F {old_nick} has changed their nickname to {new_nick}\n")

            if hasattr(self.gui, "rename_pop_out"):
                self.gui.rename_pop_out(self.server_name, old_name, new_name)
            spawn(self.save_dm_list(), loop=self.loop)
            self.update_gui_channel_list()  # Does nothing unless this server is the one on screen.
            if showing and hasattr(self.gui, "refresh_private_chat"):
                self.gui.refresh_private_chat()
        except Exception as e:
            logging.error(f"Error updating DM nickname in prtcl_NICK_dm_helper: {e}")

    def move_chat_state(self, old, new):
        """What is kept about a private chat besides its history, moved to the chat's new name: what can be
        replied to, mentions, read position and who is typing."""
        if old in self.mentions:
            self.mentions[new] = self.mentions.pop(old) + (self.mentions.get(new, []) if old != new else [])
        reply = getattr(self, 'pending_reply', None)
        if reply and reply['tab'] == old:
            reply['tab'], reply['nick'] = new, new
        source, target = self.casefold(old), self.casefold(new)
        for record in self.recent_messages.get(source, []):
            if self.casefold(record['nick']) == source:
                record['nick'] = new
        if source == target:
            return
        self.typing_board.entries.pop(source, None)
        if source in self.recent_messages:
            self.recent_messages[target] = self.recent_messages.pop(source) + self.recent_messages.get(target, [])
        if source in self.seen_msgids:
            self.seen_msgids[target] = {**self.seen_msgids.pop(source), **self.seen_msgids.get(target, {})}
        for table, pick in ((self.history_floor, max), (self.history_ceiling, min), (self.read_markers or {}, max)):
            if source in table:
                value = table.pop(source)
                table[target] = pick(value, table.get(target, value))

    def notice_line(self, tokens, target=None):
        """``-ChanServ- text``, the way a notice in server history reads. ``target`` names the channel, as
        ``-ChanServ:#chan- text``, for a place where that isn't already plain."""
        sender = tokens.hostmask.nickname if tokens.hostmask else "Server"
        where = f":{target}" if target else ""
        return f"-{self.ansi_color_nickname(sender)}{where}- {tokens.params[1]}\n"

    def prtcl_NOTICE(self, tokens):
        """Handle notices between users and to channels"""
        try:
            if self.is_own_line(tokens):
                return False  # Our own NOTICE sent back. /notice already said it was sent.
            sender = tokens.hostmask if tokens.hostmask else "Server"
            target = tokens.params[0]
            message = tokens.params[1]
            data = self.notice_line(tokens)
            if getattr(self, 'znc_connection', False) and tokens.hostmask and tokens.hostmask.nickname.lower() == '*status':
                self.znc_status_line(message)
            ssender = str(sender).lower()
            smessage = str(message).lower()

            if ssender.startswith("nickserv") and "invalid password" in smessage:
                self.show_server_alert(data)
                if self.log_on:
                    logging.info("Invalid password detected in NOTICE message.")
                return True  # Return True to indicate an "Invalid password" was detected

            if self.is_ignored(tokens):
                channel = rude_ircutil.strip_statusmsg(target, self.statusmsg, self.chantypes)
                if self.is_channel(channel) and tokens.hostmask and not message.startswith("\x01"):
                    self.store_hidden(channel, data if data.endswith("\n") else data + "\n", str(tokens.hostmask))
                return False
            self.note_source(tokens)

            if message.startswith("\x01"):
                # A reply to one of our CTCP requests. Its control characters are not for display.
                text = self.handle_ctcp_reply(tokens.hostmask.nickname if tokens.hostmask else sender, message)
                self.show_text(text, store=False)
                self.add_server_message(text, in_view=True)
                return False

            # A notice to a channel is kept in that channel's history, with any @ or + prefix dropped.
            channel = rude_ircutil.strip_statusmsg(target, self.statusmsg, self.chantypes)
            tagged = data  # For the server tab and other channels' views, which need to say which channel
            if self.is_channel(channel):
                self.add_notice_to_history(channel, self.chat_line(tokens.hostmask.nickname, data) if tokens.hostmask else data)
                tagged = self.notice_line(tokens, target)

            # Show it once: in the channel's pop-out if it has one, else in the window on screen.
            if channel in self.gui.popped_out_channels.get(self.server_name, []):
                self.pipe_mode_to_pop_out(data, channel)
            else:
                here = self.casefold(channel) == self.casefold(self.current_channel or "")
                self.show_text(data if here else tagged, store=False)
            self.add_server_message(tagged, in_view=channel not in self.gui.popped_out_channels.get(self.server_name, []))

            return False  # Return False to indicate no special case was detected
        except Exception as e:
            logging.error(f"Error in handle_notice_message: {e}")

    def drop_parted_channel(self, channel):
        """Take a channel we are no longer in out of the channel list. Its history stays."""
        folded = self.casefold(channel)
        listed = next((name for name in self.joined_channels if self.casefold(name) == folded), None)
        if listed is None:
            return
        self.joined_channels.remove(listed)
        self.highlighted_channels.get(self.server_name, {}).pop(listed, None)
        self.forget_channel_state(listed)
        self.update_gui_channel_list()
        self.keep_view_after_closing(listed)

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
                part_message = f"{self.event_stamp(tokens)}\x0304(←)\x0F {user_mask} has parted from channel {channel}: {reason}\n"
            else:
                part_message = f"{self.event_stamp(tokens)}\x0304(←)\x0F {user_mask} has parted from channel {channel}\n"

            if not self.show_full_hostmask:
                part_message = part_message.replace(str(user_mask), colored_sender)

            # Update the message history for the channel
            if self.server not in self.channel_messages:
                self.channel_messages[self.server] = {}
            if channel not in self.channel_messages[self.server]:
                self.channel_messages[self.server][channel] = []

            ours = self.casefold(user_info) == self.casefold(self.nickname)  # Our own part is shown and logged whatever the setting
            if self.show_join_part_quit_nick or ours:
                self.channel_messages[self.server][channel].append(part_message)

            # Display the message in the text_widget only if the channel matches the current channel
            if channel == self.current_channel and self.gui.irc_client == self and self.server_name in self.gui.popped_out_channels and channel not in self.gui.popped_out_channels[self.server_name]:
                if self.show_join_part_quit_nick or ours:
                    self.show_text(part_message, store=False)
            if self.server_name in self.gui.popped_out_channels and channel in self.gui.popped_out_channels[self.server_name]:
                if self.show_join_part_quit_nick or ours:
                    self.pipe_mode_to_pop_out(part_message, channel)

            if ours:
                self.log_event(self.server_name, channel,
                               f"{self.nickname} has parted from channel {channel}" + (f": {reason}" if reason else ""))
                # We left. Nobody in the channel is tracked any more.
                self.forget_channel_users(channel)
                folded = self.casefold(channel)
                if folded in self.pending_parts:
                    self.pending_parts.remove(folded)  # Our own /part, which may have been joined again since
                else:
                    self.drop_parted_channel(channel)  # Another client on a bouncer, or a raw PART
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
        if not rude_ircutil.has_params(tokens, 1):
            return
        token = tokens.params[0]
        # A token with a space, or one that is empty or starts with ':', must go as the trailing parameter.
        trailing = ':' if (not token or ' ' in token or token.startswith(':')) else ''
        await self.send_message(f'PONG {trailing}{token}')

    def prtcl_PONG(self, tokens):
        """Pong!"""
        try:
            current_time = time.monotonic()
            pong_server = tokens.params[0]  # PONG <server> <token>
            data = f"PONG from {pong_server}\n"
            token = tokens.params[-1]
            if OWN_PING_TOKEN.fullmatch(token or ""):
                # Our own PING, which the keep-alive sends every minute. Only a typed /ping shows its answer.
                if token == self.ping_token and self.ping_reply_shown:
                    self.ping_reply_shown = False   # One answer per typed /ping
                    self.add_server_message(data)
            elif pong_server.startswith('irc'):
                pass
            elif self.znc_connection and '.' in pong_server:
                pass
            else:
                self.add_server_message(data)

            if self.ping_start_time is not None and tokens.params[-1] == self.ping_token:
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
            if not rude_ircutil.has_params(tokens, 2):   # A PRIVMSG with no target or no text
                return

            self.note_playback_time(tokens)

            # A line we sent, echoed back or sent by another client through ZNC. It goes to show_own_message.
            if self.is_own_line(tokens):
                await self.handle_echoed_privmsg(tokens, self.message_time(tokens))
                return

            if self.is_ignored(tokens):
                self.store_ignored_message(tokens)
                return

            self.note_source(tokens)
            when = self.message_time(tokens)
            timestamp = when.strftime('[%H:%M:%S] ')
            sender = tokens.hostmask.nickname
            self.note_hostmask(sender, tokens.hostmask.username, tokens.hostmask.hostname)
            target = rude_ircutil.strip_statusmsg(tokens.params[0], self.statusmsg, self.chantypes)
            message = tokens.params[1]
            if sender.lower() == '*status' and getattr(self, 'znc_connection', False):
                if self.znc_status_line(message):
                    return  # The answer to the state poll, which nobody asked to see
            self.note_msgid(sender if self.is_direct_message(target) else target, tokens)

            user_mode = self.get_user_mode(sender, target)
            mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''

            # Replace emojis in the message
            message_with_emojis = self.replace_incoming_emojis(message)

            # Process green text
            gmessage = self.green_texter(message_with_emojis) 

            # A reply says what it answers. The lookup is by the msgid in the +draft/reply tag.
            if tokens.tags and tokens.tags.get('+draft/reply') and not message.startswith("\x01"):
                gmessage = self.reply_prefix(sender if self.is_direct_message(target) else target, tokens.tags['+draft/reply']) + gmessage

            if self.is_ctcp_command(message):
                await self.handle_ctcp(tokens)
                return

            private = self.is_direct_message(target)
            if private:
                sender = self.dm_name(sender)  # An open tab keeps its own capitalisation of the nick.
                target = await self.get_direct_message_target(sender, target)
                await self.prepare_direct_message(sender, target, gmessage, timestamp, mode_symbol, znc_privmsg, when=when)
            else:
                self.note_speaker(target, sender)
                await self.handle_channel_message(sender, target, gmessage, timestamp, mode_symbol, znc_privmsg, when=when)

            await self.notify_user_if_mentioned(gmessage, target, sender, timestamp, private=private)

    def prtcl_QUIT(self, tokens):
        """Handle client connection termination"""
        try:
            modes_to_strip = ''.join(self.mode_values)
            user_info = tokens.hostmask.nickname
            user_mask = tokens.hostmask
            self.user_hostmasks.pop(user_info, None)
            self.user_realnames.pop(user_info, None)
            self.who_user_data.pop(user_info, None)  # So the next user of this nick is looked up afresh.
            self.account_cache.pop(user_info, None)
            reason = tokens.params[0] if tokens.params else "No reason"
            colored_sender = self.ansi_color_nickname(user_info)
            if self.show_full_hostmask == True:
                quit_message = f"{self.event_stamp(tokens)}\x0304(←)\x0F {user_mask} has quit: {reason}\n"
            elif self.show_full_hostmask == False:
                quit_message = f"{self.event_stamp(tokens)}\x0304(←)\x0F {colored_sender} has quit: {reason}\n"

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
                    self.update_user_selector_list(channel)

            # Once for the user, whether or not we shared a channel with them.
            self.away_users_dict.pop(user_info, None)
            self.friends.mark_offline(user_info)
            self.show_quit_in_private_chat(user_info, quit_message)

        except Exception as e:
            logging.error(f"Error in handle_quit: {e}")

    def show_quit_in_private_chat(self, nickname, quit_message):
        """Add the quit line to an open private chat with ``nickname``, if there is one."""
        folded = self.casefold(nickname)
        chat = next((name for name in self.dm_list if self.casefold(name) == folded), None)
        if chat is None:
            return
        self.history_for(chat).append(quit_message)
        if chat in self.gui.popped_out_channels.get(self.server_name, []):
            self.pipe_mode_to_pop_out(quit_message, chat)
        elif self.casefold(self.current_channel or "") == folded:
            self.show_text(quit_message, store=False)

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
                if is_digits(count):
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
        if self.gui.channel_list_client is not self:
            return  # Not the server the list window was opened for
        try:
            channel_name = tokens.params[1]
            user_count = tokens.params[2]
            topic = tokens.params[3]
            # Add the channel information to a dictionary or list (to be implemented)
            self.gui.download_channel_list[channel_name] = {
                'user_count': user_count,
                'topic': topic
            }
            window = getattr(self.gui, "channel_window", None)
            if window is not None:
                await window.update_channel_info(channel_name, user_count, topic)
        except Exception as e:
            logging.error(f"Error in handle_list_response: {e}")

    async def prtcl_323(self):
        """RPL_LISTEND"""
        if self.gui.channel_list_client is not self:
            return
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

            # A set beside the list, so the "is this name new" test doesn't scan the list for every name
            listed = self.channel_users[current_channel]
            known = set(listed)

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
                if raw_user not in known:
                    known.add(raw_user)
                    listed.append(raw_user)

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

            asked = self.expecting("motd")   # /motd answers where you typed it. At connect it goes to the server tab.
            self.add_server_message(f"Message of the Day:\n{full_motd}\n", in_view=asked)
            if asked:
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
                self.whois_requested.discard(self.casefold(nickname))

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
        self.add_server_message(f"SASL authentication successful{name}.")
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
            self.add_server_message(message, in_view=True)

            # A key the server refused is no use on the next try, and a refused join confirms nothing.
            self.pending_join_keys.pop(self.casefold(channel), None)
            (getattr(self, 'save_on_join', None) or {}).pop(self.casefold(channel), None)  # Never saved: the join was refused
            self.switch_on_join.discard(self.casefold(channel))
            if tokens.command == "475":
                self.channel_keys.pop(self.casefold(channel), None)

            # Make sure to remove the channel 
            if channel in self.joined_channels:
                self.joined_channels.remove(channel)
                self.update_gui_channel_list()
        except Exception as e:
            logging.error(f"Error in unable_to_join_channel: {e}")
