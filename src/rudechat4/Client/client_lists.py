"""The ignore list, the DM list and ASCII art macros. Mixed into ``RudeChatClient``."""
import asyncio
import logging
import os

import aiofiles

from rudechat4.Client import rude_ircutil
from rudechat4.Util.atomic_write import write_text_atomically
from rudechat4.global_variables import G_CONFIG_DIR, G_SOURCE_DIR, HOSTMASK_RE


class ListsMixin:
    """The ignore list, the DM list and ASCII art macros."""

    async def load_ascii_art_macros(self):
        """Load ASCII art from files into a dictionary asynchronously."""
        self.show_text("\nLoading ASCII art macros...\n")
        ASCII_ART_DIRECTORY = os.path.join(G_SOURCE_DIR, 'Resources', 'Macros')

        for file in os.listdir(ASCII_ART_DIRECTORY):
            if file.endswith(".txt"):
                file_path = os.path.join(ASCII_ART_DIRECTORY, file)
                async with aiofiles.open(file_path, 'r', encoding='utf-8') as f:
                    macro_name, _ = os.path.splitext(file)
                    self.ASCII_ART_MACROS[macro_name] = await f.read()

    async def update_available_macros(self):
        """Update the available macros list."""
        self.show_text("Reloading Macros...\n")
        self.ASCII_ART_MACROS = {}
        await self.load_ascii_art_macros()
        self.show_text("Macros Reloaded!\n")
        available_macros = ", ".join(self.ASCII_ART_MACROS.keys())
        self.show_text(f"Available ASCII art macros: {available_macros}\n") 

    async def lookup_user(self, nickname):
        """Send WHO for one user, for the User Info window. True once the answer is in."""
        await self.send_who(nickname)
        for _ in range(50):   # Up to five seconds for the reply
            await asyncio.sleep(0.1)
            if nickname in self.who_user_data:
                return True
        return False

    async def userhost_of(self, nickname):
        """The ``(username, host)`` of a nickname typed in any capitals, or None. Asks the server when
        nothing has been seen from them yet."""
        def seen():
            wanted = self.casefold(nickname)
            for name in (*self.who_user_data, *self.user_hostmasks):
                if self.casefold(name) == wanted and self.known_userhost(name):
                    return self.known_userhost(name)
            source = self.source_of(nickname)   # Such as someone who has since quit
            return tuple(source.split('!', 1)[1].split('@', 1)) if source else None

        if seen() is None:
            await self.send_who(nickname)
            for _ in range(20):   # Up to two seconds for the reply
                await asyncio.sleep(0.1)
                if seen():
                    break
        return seen()

    async def ignore_user_from_gui(self, nickname):
        """Ignore by nickname, from the user list or ``/ignore <nickname>``."""
        try:
            if self.is_own_nick(nickname):
                self.show_text("You can't ignore yourself.\n")
                return
            userhost = await self.userhost_of(nickname)
            if userhost is None:
                self.show_text(f"No hostmask found for {nickname}. Are they online? "
                               f"/ignore {nickname}!*@* ignores the nickname alone.\n")
                return
            ignore_data = f"*!{userhost[0]}@{userhost[1]}"
            if ignore_data not in self.ignore_list:
                self.ignore_list.append(ignore_data)
                await self.save_ignore_list()
                await self.apply_ignore_change()
                self.show_text(f"You've ignored {nickname} - {ignore_data}.\n")
            else:
                self.show_text(f"User Already In Ignore List {nickname} - {ignore_data}.\n")

        except Exception as e:
            logging.error(f"Error in ignore_user_from_gui: {e}")

    async def unignore_user_from_gui(self, nickname):
        """Remove every mask that covers ``nickname``. For someone who can't be found, only masks that name them."""
        try:
            userhost = await self.userhost_of(nickname)
            if userhost:
                hostmask = f"{nickname}!{userhost[0]}@{userhost[1]}"
                matched = [m for m in self.ignore_list if rude_ircutil.mask_matches(m, hostmask, self.casemapping)]
            else:
                matched = [m for m in self.ignore_list
                           if self.casefold(m.split('!')[0]) == self.casefold(nickname)]
            if not matched:
                self.show_text(f"User Not Found In Ignore List {nickname}.\n")
                return
            self.ignore_list = [m for m in self.ignore_list if m not in matched]
            await self.save_ignore_list()
            await self.apply_ignore_change()
            self.show_text(f"You've unignored {nickname} - {', '.join(matched)}.\n")

        except Exception as e:
            logging.error(f"Error in unignore_user_from_gui: {e}")

    @staticmethod
    def is_nickname(text):
        """True for a bare nickname, as opposed to a mask."""
        return not set(text) & set("!@*?.")

    def is_valid_hostmask(self, mask: str) -> bool:
            return bool(HOSTMASK_RE.match(mask))

    async def ignore_user(self, args):
        if len(args) == 1:
            ignored_users = "Ignored: " + ", ".join(self.ignore_list)
            self.show_text(f"{ignored_users}\n")
            return

        if len(args) == 2 and self.is_nickname(args[1]):
            await self.ignore_user_from_gui(args[1])
            return

        if len(args) != 2 or not self.is_valid_hostmask(args[1]):
            self.show_text("Usage: /ignore <nickname or nick!user@host>\n")
            return

        user_to_ignore = args[1]
        if user_to_ignore not in self.ignore_list:
            self.ignore_list.append(user_to_ignore)
            await self.save_ignore_list()
            await self.apply_ignore_change()
            self.show_text(f"You've ignored {user_to_ignore}.\n")
        else:
            self.show_text(f"{user_to_ignore} is already in your ignore list.\n")

    async def unignore_user(self, args):
        if len(args) == 2 and self.is_nickname(args[1]):
            await self.unignore_user_from_gui(args[1])
            return

        if len(args) != 2 or not self.is_valid_hostmask(args[1]):
            self.show_text("Usage: /unignore <nickname or nick!user@host>\n")
            return

        user_to_unignore = args[1]
        if user_to_unignore in self.ignore_list:
            self.ignore_list.remove(user_to_unignore)
            await self.save_ignore_list()
            await self.apply_ignore_change()
            self.show_text(f"You've unignored {user_to_unignore}.\n")
        else:
            self.show_text(f"{user_to_unignore} is not in your ignore list.\n")

    def list_file_key(self):
        """Name used in this server's own list files, such as <key>_ignore_list.txt."""
        return self.server_name or self.server

    @staticmethod
    def server_files(name):
        """The files kept for the server called ``name``."""
        return (f'channel_messages_{name}.json', f'{name}_away_users.json', f'{name}_ignore_list.txt',
                f'{name}_open_dms.txt', f'{name}_friend_list.txt',
                f'{name}_playback.txt', f'{name}_chathistory.json')

    @classmethod
    def move_server_files(cls, old, new):
        """Give a renamed server's files their new names. A file already under a new name is never
        written over. Returns the old names of the files that stayed."""
        kept = []
        for source, target in zip(cls.server_files(old), cls.server_files(new)):
            source_path = os.path.join(G_CONFIG_DIR, source)
            target_path = os.path.join(G_CONFIG_DIR, target)
            if not os.path.exists(source_path):
                continue
            try:
                if os.path.exists(target_path):
                    kept.append(source)
                else:
                    os.rename(source_path, target_path)
            except OSError as e:
                logging.error(f"Could not rename {source}: {e}")
                kept.append(source)
        return kept

    def match_file_capitals(self):
        """Give this server's files the capitals its name has now.

        A change of capitals in the server name is the same server, but Linux would look for new files and
        leave the history and lists behind. Call this before any of them is read.
        """
        if not self.server_name:
            return
        name = self.server_name
        wanted = self.server_files(name)
        try:
            present = os.listdir(G_CONFIG_DIR)
            for target in wanted:
                if target in present:
                    continue
                old = next((found for found in present if found.lower() == target.lower()), None)
                if old:
                    os.rename(os.path.join(G_CONFIG_DIR, old), os.path.join(G_CONFIG_DIR, target))
        except OSError as e:
            logging.error(f"Could not rename the files of {name}: {e}")

    def ignore_list_path(self):
        return os.path.join(G_CONFIG_DIR, f'{self.list_file_key()}_ignore_list.txt')

    async def save_ignore_list(self):
        file_path = self.ignore_list_path()

        # Saves run one at a time and swap in a complete file, so two saves can't interleave
        # and a crash can't truncate the list. The text is built now, from the list as it is now.
        content = "".join(f"{user}\n" for user in self.ignore_list)
        await write_text_atomically(file_path, content, private=True)

    async def save_dm_list(self):
        file_path = os.path.join(G_CONFIG_DIR, f'{self.server_name}_open_dms.txt')

        # open_dm and close_dm start a save each without waiting. The text is built now, from the
        # list as it is now, and the saves of this file run one at a time.
        content = "".join(f"{user}\n" for user in self.dm_list)
        await write_text_atomically(file_path, content, private=True)

    def load_ignore_list(self):
        file_path = self.ignore_list_path()
        # A server with no file yet starts from the old shared ignore_list.txt, so lists made before per-server files aren't lost.
        legacy_path = os.path.join(G_CONFIG_DIR, 'ignore_list.txt')

        source = file_path if os.path.exists(file_path) else legacy_path
        if os.path.exists(source):
            with open(source, "r", encoding='utf-8') as f:
                self.ignore_list = [line.strip() for line in f if line.strip()]
        else:
            self.ignore_list = []

        if not os.path.exists(file_path):
            with open(file_path, "w", encoding='utf-8') as f:
                for user in self.ignore_list:
                    f.write(f"{user}\n")

    def load_dm_list(self):
        # Construct the full path for the ignore_list.txt
        file_path = os.path.join(G_CONFIG_DIR, f'{self.server_name}_open_dms.txt')

        if os.path.exists(file_path):
            with open(file_path, "r", encoding='utf-8') as f:
                self.dm_list = [line.strip() for line in f.readlines()]
                for nickname in self.dm_list:
                    if nickname not in self.cap_who_for_chan:
                        self.cap_who_for_chan.append(nickname)
        else:
            # If the file doesn't exist, create it
            with open(file_path, "w", encoding='utf-8') as f:
                pass

    def reload_ignore_list(self):
        self.ignore_list = []
        self.load_ignore_list()
        self.show_text(f"Ignore List reloaded.\n")
