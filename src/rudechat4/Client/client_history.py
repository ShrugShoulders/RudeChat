"""Saving and loading message history, away users and the chat logs. Mixed into ``RudeChatClient``."""
import asyncio
from datetime import datetime
import json
import logging
import os
import re

import aiofiles

from rudechat4.Client.client_ignored import pack_line, unpack_line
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

    moved_hosts = frozenset()  # Earlier addresses whose history has moved to the one in use

    async def load_channel_messages(self, unnamed=False):
        file_path = os.path.join(G_CONFIG_DIR, f'channel_messages_{self.server_name}.json')
        try:
            self.channel_messages = await self._read_history(file_path)
        except FileNotFoundError:
            self.channel_messages = await self._unnamed_history() if unnamed else {}
        except ValueError as e:
            logging.error(f"The history file {file_path} is damaged: {e}")
            self._set_history_aside(file_path)
            self.channel_messages = {}
        self.adopt_history()

    async def _unnamed_history(self):
        """This server's lines from the file earlier versions shared between servers with no name.

        The file is left as it is, since another such server may have lines in it.
        """
        try:
            data = await self._read_history(os.path.join(G_CONFIG_DIR, 'channel_messages_None.json'))
        except (OSError, ValueError):
            return {}
        return {self.server: data[self.server]} if self.server in data else {}

    @staticmethod
    async def _read_history(file_path):
        """The history in a file, empty for an empty one. Raises ``ValueError`` when it isn't a history."""
        async with aiofiles.open(file_path, 'r') as file:
            content = await file.read()  # Bytes that are not text raise UnicodeDecodeError, a ValueError
        data = json.loads(content) if content else {}
        if not isinstance(data, dict):
            raise ValueError("not a table of channels")
        for chats in data.values():
            if isinstance(chats, dict):
                for name, lines in chats.items():
                    if isinstance(lines, list):
                        chats[name] = [unpack_line(line) for line in lines]
        return data

    def _set_history_aside(self, file_path):
        """Rename a damaged history file so it is kept, and say so. False when it could not be moved."""
        target, number = f"{file_path}.damaged", 1
        while os.path.exists(target):
            number += 1
            target = f"{file_path}.damaged.{number}"
        try:
            os.replace(file_path, target)
        except OSError as e:
            logging.error(f"Could not set {file_path} aside: {e}")
            return False
        try:
            self.add_server_message(f"The chat history could not be read, so a new one was started. "
                                    f"The old file is kept as {os.path.basename(target)} in the config folder.\n")
        except Exception as e:  # Telling the user must not stop the load or the save
            logging.error(f"Could not report the damaged history file: {e}")
        return True

    def adopt_history(self):
        """Bring history kept under an earlier address of this server to the one in use.

        Lines are stored under the server's address, so this runs when the file is read and whenever the
        address changes. The file belongs to one server, so everything in it is that server's.
        """
        earlier = [host for host, chats in self.channel_messages.items()
                   if host != self.server and isinstance(chats, dict)]
        if not earlier:
            return
        merged = {}
        for host in [*earlier, self.server]:  # The address in use has the newest lines, so they go last
            for name, lines in self.channel_messages.pop(host, {}).items():
                merged.setdefault(name, []).extend(lines)
        self.channel_messages[self.server] = merged
        self.moved_hosts = (self.moved_hosts | set(earlier)) - {self.server}  # The next save takes these out of the file

    async def save_all_client_channel_messages(self):
        """Save every client's history at the same time, each with a 5 second limit."""
        async def save_one(client):
            try:
                await asyncio.wait_for(client.save_channel_messages(), timeout=5.0)
            except Exception as e:
                logging.error(f"Failed to save channel messages for {getattr(client, 'server_name', 'unknown')}: {e}")

        await asyncio.gather(*(save_one(client) for client in list(self.gui.clients.values()) if client))

    def playback_path(self):
        return os.path.join(G_CONFIG_DIR, f'{self.server_name}_playback.txt')

    def load_playback_time(self):
        """The time of the newest line in the saved history, for ZNC playback. 0 when there is none."""
        try:
            with open(self.playback_path(), encoding='utf-8') as file:
                self.playback_since = max(self.playback_since, float(file.read().strip()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            logging.error(f"Could not read the playback time: {e}")
        self.load_history_floors()

    _saved_state = None   # What the last successful save wrote, so an unchanged history isn't written again

    def _history_state(self, file_path):
        """Everything a save writes. The lines are the same string objects from save to save, so taking and
        comparing this costs little next to reading and rewriting the file."""
        chats = tuple((host, tuple((name, tuple(lines)) for name, lines in table.items()))
                      for host, table in self.channel_messages.items())
        return file_path, chats, self.moved_hosts, self.playback_since, tuple(sorted(self.history_floor.items()))

    async def save_channel_messages(self):
        file_path = os.path.join(G_CONFIG_DIR, f'channel_messages_{self.server_name}.json')

        # One lock per server name, shared by every client, so saves of the same file never overlap.
        # It is released on any exit, including a cancelled wait_for at shutdown.
        async with self.gui.save_lock(self.server_name):
            since = self.playback_since  # Taken now: no newer than the lines about to be written
            try:
                state = self._history_state(file_path)
                if state == self._saved_state and os.path.exists(file_path):
                    return

                # Read existing data
                existing_messages = {}
                if os.path.exists(file_path):
                    try:
                        existing_messages = await self._read_history(file_path)
                    except ValueError as e:
                        logging.error(f"The history file {file_path} is damaged: {e}")
                        if not self._set_history_aside(file_path):
                            return  # Never written over: something may still be recovered from it

                # Update existing data with new channel messages
                existing_messages.update(self.channel_messages)
                for host in self.moved_hosts:  # Their lines are under the address in use now
                    if host not in self.channel_messages:
                        existing_messages.pop(host, None)

                # A DCC chat (a tab named =nick) can't be reopened, so its lines are not kept in the history file.
                # Filtered into new dictionaries: the inner ones are shared with the history in memory.
                existing_messages = {
                    server: {name: [pack_line(line) for line in lines]
                             for name, lines in chats.items() if not name.startswith("=")}
                    if isinstance(chats, dict) else chats
                    for server, chats in existing_messages.items()
                }

                # A temp file, flushed to disk and swapped in, so a crash or a failed save leaves the old file
                # intact. Only the owner may read it: the history holds private messages. The flush can be slow,
                # so it runs in a thread. A save that is cancelled still waits for it, or the next save could
                # be overwritten by this older one.
                writing = asyncio.ensure_future(asyncio.to_thread(
                    write_text_atomically_sync, file_path, json.dumps(existing_messages, indent=2), private=True))
                try:
                    await asyncio.shield(writing)
                except asyncio.CancelledError:
                    await writing
                    raise
                if since:
                    touch_private(self.playback_path())
                    with open(self.playback_path(), 'w', encoding='utf-8') as file:
                        file.write(str(since))
                self.save_history_floors()
                self._saved_state = state

            except Exception as e:
                logging.error(f"Error occurred while saving channel messages: {e}")

    def trim_messages(self):
        for server, channels in self.channel_messages.items():
            # Trim the message history for remaining channels to the last 800 messages
            for channel, messages in channels.items():
                channels[channel] = self.trimmed(messages, 800)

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
            if self.is_direct_message(channel):
                channel = sender
            # Construct the full path for the log file inside the Logs directory
            filename = log_file_path(logs_directory, server, channel)

            # A background thread creates the folder and writes the line, so this returns at once.
            write_log_line(filename, log_line)
        except Exception as e:
            logging.error(f"Error logging message: {e}")

    def log_event(self, server, channel, text):
        """Write an event, such as our own join, to the channel's log as ``[time] --> text``."""
        if not self.use_logging:
            return
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        try:
            filename = log_file_path(os.path.join(G_CONFIG_DIR, 'Logs'), server, channel)
            write_log_line(filename, f'[{timestamp}] --> {text}\n')
        except Exception as e:
            logging.error(f"Error logging event: {e}")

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

        self.channel_messages.setdefault(server_name, {}).setdefault(channel, []).append(formatted_message)
