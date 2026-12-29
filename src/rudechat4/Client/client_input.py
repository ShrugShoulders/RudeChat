"""What the user types, and running slash commands. Mixed into ``RudeChatClient``."""
import asyncio
from datetime import datetime
import logging
import os
import platform
import shutil
import subprocess

from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_common import _pop_out_context
from rudechat4.Client.rude_pronouns import replace_pronouns
from rudechat4.global_variables import G_CONFIG_DIR, G_SOURCE_DIR


class InputMixin:
    """What the user types, and running slash commands."""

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
                key = args[2] if len(args) == 3 else None
                await self.join_then_show(args[1], key)
                self.remember_channel(args[1], key)
            case "query": await self.cmd_query(args, timestamp)
            case "split": self.cmd_split(args)
            case "unsplit": self.cmd_unsplit(args)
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
            case "scrollback": await self.cmd_scrollback(args)
            case "reply": await self.cmd_reply(args)
            case "react" | "unreact": await self.cmd_react(args, remove=primary_command == "unreact")
            case "delete" | "deletefrom": await self.cmd_delete(args, someone=primary_command == "deletefrom")
            case "chathistory": await self.cmd_chathistory(args)
            case "motd" | "lusers" | "admin" | "info" | "version" | "stats": await self.cmd_server_query(primary_command, args)
            case "search": self.cmd_search(user_input)
            case "quote": # sends raw IRC message to the server
                if len(args) < 2:
                    self.show_text(f"Error: Please provide a raw IRC command after /quote.\n") 
                    return

                raw_command = rude_ircutil.text_after(args, 1)
                # What is shown is also saved in the history, so a password typed here is masked.
                if await self.send_message(raw_command):
                    self.show_text(f"Sent raw command: {self.hide_secrets(raw_command)}\n")
                else:
                    self.user_send_failed = True  # The text goes back in the box
                    self.show_text(f"Not sent: {self.hide_secrets(raw_command)}\n", store=False)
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
                    pieces = self.text_pieces(nickname, rude_ircutil.text_after(args, 2))
                    for number, message in enumerate(pieces):  # A long text goes as several lines, as typed text does
                        if number:
                            await self.pace(0.7)
                        if not await self.send_user_message(f"PRIVMSG {nickname} :{message}"):
                            return
                        target = rude_ircutil.strip_statusmsg(nickname, self.statusmsg, self.chantypes)
                        if target.startswith(tuple(self.chantypes)):
                            # A channel is never a private chat. Its history gets the line if we are in it.
                            folded = self.casefold(target)
                            joined = next((name for name in self.joined_channels if self.casefold(name) == folded), None)
                            if joined is not None and self.local_echo():
                                self.query_msg_handler(joined, message, timestamp)
                        else:
                            if self.local_echo():
                                self.query_msg_handler(nickname, message, timestamp)
                            if nickname not in self.joined_channels:
                                self.open_dm(nickname)
                        if self.local_echo() or self.casefold(nickname) != self.casefold(self.current_channel or ""):
                            # Under echo-message the private chat shows the line, and a password never goes on screen.
                            shown = message if self.local_echo() else self.visible_text(nickname, message)
                            self.show_text(f'{self.nickname} \x0312(→)\x0F {nickname}: {shown}\n')
                    await self.register_user_activity()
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
                target = parts[1]
                self.note_whois_request(target)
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
                # The window first: replies can arrive while the send is still being awaited.
                self.gui.show_channel_list_window(self)
                await self.send_message("LIST")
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
                    await self.ping_server(show_reply=True)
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
                    self.add_server_message(data, in_view=True)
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
            case "attach": await self.cmd_attach(args)
            case "znc": await self.cmd_znc(args)
            case "watch": await self.cmd_watch(args)
            case "broadcast": await self.cmd_broadcast(args)
            case "logs" | "fortunes" | "macros" | "swhois" | "sounds": self.show_file_folder(primary_command)
            case "mock": await self.cmd_mock(args)
            case None: await self.handle_user_input(user_input, timestamp)
            case _:
                # Not one of ours. A word like cs or ns may be an alias the server knows, so it is sent as typed.
                if primary_command.isascii() and primary_command.isalnum() and len(primary_command) <= 32:
                    await self.send_message(rude_ircutil.text_after(args, 0))
                else:
                    self.show_text(f"Unknown command: /{primary_command}\n", store=False)
                return True
        return True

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
                    if not line.strip():
                        continue  # A blank line of art would be a PRIVMSG with no text, which the server refuses
                    if not await self.send_user_message(f'PRIVMSG {channel} :{formatted_message.rstrip(chr(10))}'):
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
