"""Mention highlighting, notifications and sounds. Mixed into ``RudeChatClient``."""
import logging
import os
import shutil
import subprocess
import sys
import threading

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor

from rudechat4.Util import sound
from rudechat4.global_variables import G_SOURCE_DIR


class AlertsMixin:
    """Mention highlighting, notifications and sounds."""

    def remove_bang_channels(self):
        try:
            for server, channels in self.channel_messages.items():
                # Identify keys to be deleted
                keys_to_delete = [channel for channel in channels.keys() if channel.startswith('!') and channel.endswith('!')]

                # Delete identified keys
                for key in keys_to_delete:
                    del channels[key]
        except Exception as e:
            logging.error(f'Error in remove_bang_channels: {e}')

    def remove_help_info(self):
        try:
            for server, channels in self.channel_messages.items():
                if "!HELP!" in channels:
                    del channels["!HELP!"]
        except Exception as e:
            logging.error(f'Error in remove_help_info: {e}')

    async def notify_user_of_mention(self, server, channel, sender, message):
        # Highlight the mentioned channel in the channel_selector_list if it's not selected
        if (channel != self.current_channel) or (sender != self.current_channel):
            self.highlight_channel(channel)

        # Highlight the server in the server box if it's not selected
        self.highlight_server(is_mention=True)

        # Play the beep sound/notification
        if self.use_beep_noise == True:
            await self.trigger_beep_notification(sender=sender, channel_name=channel, message_content=message)

    async def notify_user_of_private_message(self, sender, message, is_action=False):
        """The sound and the desktop notification for a private message that doesn't mention you.

        The tab is highlighted the usual way when the message is shown, and nothing goes in /mentions.
        """
        if self.use_beep_noise == True:
            text = f"* {sender} {message}" if is_action else message
            await self.trigger_beep_notification(sender=sender, channel_name=sender, message_content=text)

    def highlight_channel(self, channel):
        try:
            # Ensure the channel is part of the joined_channels before highlighting
            if channel in self.joined_channels and self.gui.irc_client == self:
                if channel != self.current_channel:
                    # Find and highlight the channel in the GUI listbox
                    for idx in range(self.gui.channel_selector_list.count()):
                        if self.gui.channel_selector_list.item(idx).text() == channel:
                            self.gui.channel_selector_list.item(idx).setBackground(QColor(self.mention_note_color))
                            self.gui.channel_selector_list.scrollToItem(self.gui.channel_selector_list.item(idx))
                            break
        except Exception as e:
            logging.error(f"Exception in highlight_channel: {e}")

    def highlight_server(self, server_activity=False, is_mention=False):
        idx = -1 # Initialize index to -1 (not found)

        # 1. Iterate through the QComboBox items to find the correct server index
        for i in range(self.gui.server_selector_box.count()):
            item_text = self.gui.server_selector_box.itemText(i)
            # An entry is the name, or "name - 23ms" once it has a ping. A name can hold a hyphen but not a space.
            clean_item_name = item_text.split(' ', 1)[0]
            
            # Check if the cleaned item name matches the current server's name
            if clean_item_name == self.server_name:
                idx = i
                break
            
        if idx != -1:
            bg_color_str = None
            
            if server_activity:
                bg_color_str = self.activity_note_color

            if is_mention and self.gui.irc_client != self:
                bg_color_str = self.mention_note_color

            # Apply the Highlight if a color was determined
            if bg_color_str:
                fg_color_str = self.gui.list_server_fg
                
                # Convert color strings to QColor objects
                bg_color = QColor(bg_color_str)
                fg_color = QColor(fg_color_str)
                
                # Apply Background Color to the item
                self.gui.server_selector_box.setItemData(
                    idx,
                    bg_color,
                    Qt.ItemDataRole.BackgroundRole
                )
                
                # Apply Foreground Color to the item
                self.gui.server_selector_box.setItemData(
                    idx,
                    fg_color,
                    Qt.ItemDataRole.ForegroundRole
                )

                # Store the colors in the gui's tracking dictionary
                self.gui.server_colors[idx] = {'fg': fg_color_str, 'bg': bg_color_str}

        return

    def is_reading_private_chat(self, name):
        """True when ``name`` is a private chat and it is the tab on screen: you are reading it as the line arrives."""
        if not name or not self.current_channel or name.startswith(tuple(self.chantypes)):
            return False
        return self.is_displayed() and self.casefold(name) == self.casefold(self.current_channel)

    async def trigger_beep_notification(self, sender=None, channel_name=None, message_content=None):
        """
        You've been pinged! Plays a beep or noise on mention.

        A private chat that is selected makes no sound, since the line is in front of you. The desktop notification
        is left to ``trigger_desktop_notification``, which already stays quiet while the window is in focus.
        """
        try:
            thread = None
            private = bool(channel_name) and not channel_name.startswith(tuple(self.chantypes))
            if self.is_reading_private_chat(channel_name):
                pass
            elif sys.platform.startswith("linux"):
                thread = threading.Thread(target=self.linux_trigger_sound, args=(private,), daemon=True)  # A stuck player must not keep RudeChat running

            elif sys.platform == "darwin":
                # macOS-specific notification sound using afplay
                thread = threading.Thread(target=self.mac_trigger_sound, args=(private,), daemon=True)

            elif sys.platform == "win32":
                # Windows-specific notification using winsound
                thread = threading.Thread(target=self.win_trigger_sound, args=(private,), daemon=True)

            if thread:
                thread.start()
                self.ping_threads.append(thread)

            # Trigger desktop notification
            self.gui.trigger_desktop_notification(sender, channel_name, message_content, server=self.server_name)
        except Exception as e:
            logging.error(f"Error triggering desktop notification: {e}")

    def wait_for_threads(self):
        """Wait for all threads to finish."""
        if self.ping_threads:
            for thread in list(self.ping_threads):
                # Check if the thread is already stopped
                if "stopped" in str(thread):
                    thread.join()
                    self.ping_threads.remove(thread)
                else:
                    return
        else:
            return

    def custom_sound_path(self, private=False):
        """The file played for a ping when ``custom_sounds`` is on. A private message tries the Private Message
        Sound File first, then the Mention Sound File, then the built-in sound. A chosen file that can't be played
        is skipped, and that is logged once."""
        built_in = os.path.join(G_SOURCE_DIR, "Resources", "Sounds", "Notification4.wav")
        chosen = [getattr(self, 'private_sound_file', '')] if private else []
        chosen.append(getattr(self, 'custom_sound_file', ''))
        for path in (path.strip() for path in chosen if path and path.strip()):
            problem = sound.check_sound_file(path)
            if problem is None:
                return path
            if getattr(self, 'sound_problem_logged', None) != path:
                self.sound_problem_logged = path
                logging.warning(f"{problem} Using another sound instead.")
        return built_in

    def play_custom_sound(self, private=False):
        problem = sound.play_sound_file(self.custom_sound_path(private))
        if problem:
            logging.error(f"Could not play the notification sound: {problem}")

    def mac_trigger_sound(self, private=False):
        if self.custom_sounds:
            self.play_custom_sound(private)
        elif shutil.which("afplay"):
            subprocess.run(["afplay", "/System/Library/Sounds/Ping.aiff"], check=False)

    def linux_trigger_sound(self, private=False):
        if self.custom_sounds:
            self.play_custom_sound(private)
            return
        # The bundled sound, through whichever player is installed. A terminal bell is only the last resort:
        # a program started from a menu has no terminal, and a shell's own `echo -e` differs from shell to shell.
        problem = sound.play_sound_file(os.path.join(G_SOURCE_DIR, "Resources", "Sounds", "Notification4.wav"))
        if problem is None:
            return
        if getattr(self, 'sound_problem_logged', None) != problem:
            self.sound_problem_logged = problem
            logging.warning(f"The built-in ping could not be played: {problem} Using the terminal bell.")
        try:
            with open("/dev/tty", "w") as terminal:
                terminal.write("\a")
        except OSError:
            pass  # No terminal: there is nothing else to ring

    def win_trigger_sound(self, private=False):
        try:
            if self.custom_sounds:
                self.play_custom_sound(private)
                return
            import winsound
            duration = 75  # milliseconds
            frequency = 1200  # Hz
            winsound.Beep(frequency, duration)
        except Exception as e:
            logging.error(f"Error triggering Windows beep sound: {e}")
