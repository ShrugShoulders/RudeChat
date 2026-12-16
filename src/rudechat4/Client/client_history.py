"""Saving and loading message history, away users and the chat logs. Mixed into ``RudeChatClient``."""
import asyncio
from datetime import datetime
import json
import logging
import os
import re

import aiofiles

from rudechat4.Util.atomic_write import touch_private, write_text_atomically_sync
from rudechat4.Util.rude_log_writer import log_file_path, write_line as write_log_line
from rudechat4.global_variables import G_CONFIG_DIR


class HistoryMixin:
    """Saving and loading message history, away users and the chat logs."""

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

    def trim_messages(self):
        for server, channels in self.channel_messages.items():
            # Trim the message history for remaining channels to the last 800 messages
            for channel, messages in channels.items():
                channels[channel] = messages[-800:]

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
