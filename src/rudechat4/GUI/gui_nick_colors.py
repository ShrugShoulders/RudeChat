"""Nickname colours and the file that keeps them. Mixed into ``RudeGui``."""
import logging
import random

from rudechat4.Util import config_store
from rudechat4.Util.nick_cleaner import clean_nicknames


class NickColorMixin:
    """Nickname colours and the file that keeps them."""

    def reset_nick_colors(self):
        self.nickname_colors = self.load_nickname_colors()

    def generate_random_color(self):
        while True:
            # Generate random values for each channel
            r = random.randint(50, 255)
            g = random.randint(50, 255)
            b = random.randint(50, 255)

            if max(r, g, b) - min(r, g, b) > 50:
                return "#{:02x}{:02x}{:02x}".format(r, g, b)

    def load_nickname_colors(self):
        """Loads the saved nickname colours for use when formatting text.
        
        Returns:
            JSON Object, where each key is a nickname and its corresponding value is a colour in hex format.
        """
        if not self.generate_nickname_colors:
            try:
                old_data = config_store.read_nickname_colors()
                # Keep keys, but set all to window_fg
                return {nickname: self.window_fg for nickname in old_data}
            except (FileNotFoundError, ValueError):
                return {}
        else:
            try:
                nickname_colors = config_store.read_nickname_colors()
                
                if nickname_colors:
                    first_key = next(iter(nickname_colors))
                    
                    if nickname_colors[first_key] == self.window_fg:
                        try:
                            # Attempt to load from the backup file
                            return config_store.read_nickname_colors(backup=True)
                        except (FileNotFoundError, ValueError):
                            # If backup fails, fallback to generating random colors
                            logging.warning("Backup colors missing or corrupt. Generating new random colors.")
                            return {
                                user: (self.main_nickname_color if user == self.irc_client.nickname 
                                    else self.generate_random_color())
                                for user in nickname_colors
                            }
                    else:
                        return nickname_colors

                return {}

            except (FileNotFoundError, ValueError):
                return {}
            except Exception as e:
                logging.error(f"Unexpected error: {e}")
                return {}

    def schedule_nickname_colors_save(self, bak_rewrite=False, bak_check=False):
        """Mark the colour files as out of date and write them once, shortly after the last change."""
        self.colors_dirty = True
        self.colors_bak_rewrite = self.colors_bak_rewrite or bak_rewrite
        self.colors_bak_check = self.colors_bak_check or bak_check
        if not self.colors_save_timer.isActive():
            self.colors_save_timer.start()

    def flush_nickname_colors(self):
        """Write any pending nickname colour changes now. Safe to call when nothing is pending."""
        self.colors_save_timer.stop()
        if not (self.colors_dirty or self.colors_bak_rewrite or self.colors_bak_check):
            return
        bak_rewrite, bak_check = self.colors_bak_rewrite, self.colors_bak_check
        self.colors_dirty = self.colors_bak_rewrite = self.colors_bak_check = False
        if bak_rewrite:
            self.save_nickname_colors_bak()  # Writes every colour, so it also covers the missing-nick check.
        elif bak_check:
            self.update_bak_file()
        self.save_nickname_colors()

    def update_bak_file(self):
        try:
            # Load existing backup data
            try:
                bak_data = config_store.read_nickname_colors(backup=True)
            except FileNotFoundError:
                return

            # Find keys in current session that aren't in the backup
            new_keys_found = False
            for nickname in self.nickname_colors:
                if nickname not in bak_data:
                    if nickname == self.irc_client.nickname:
                        bak_data[nickname] = self.main_nickname_color
                    else:
                        bak_data[nickname] = self.generate_random_color()
                    new_keys_found = True

            # Only write to disk if we actually added something new
            if new_keys_found:
                config_store.write_nickname_colors(bak_data, backup=True)
                #logging.info(f"Updated {nickname_colors_path_bak} with new nicknames.")

        except Exception as e:
            logging.error(f"Failed to update backup file: {e}")

    def save_nickname_colors_bak(self):
        clean_nicks = clean_nicknames(self.nickname_colors)
        try:
            config_store.write_nickname_colors(clean_nicks, backup=True)
        except Exception as e:
            logging.error(f"An unexpected error occurred while saving nickname colors bak: {e}. Unable to save nickname colors.")

    def save_nickname_colors(self):
        clean_nicks = clean_nicknames(self.nickname_colors)
        try:
            config_store.write_nickname_colors(clean_nicks)
        except Exception as e:
            logging.error(f"An unexpected error occurred while saving nickname colors: {e}. Unable to save nickname colors.")
