"""The user list, the labels around it and who is away. Mixed into ``RudeGui``."""
import logging

from PyQt6.QtGui import QColor
from rudechat4.GUI.gui_theme import users_label_style


class UserListMixin:
    """The user list, the labels around it and who is away."""

    # GUI
    def update_nick_channel_label(self):
        """Update the label with the current nickname and channel."""
        nickname = self.irc_client.nickname if self.irc_client.nickname else "Nickname"
        channel = self.irc_client.current_channel if self.irc_client.current_channel else "#Channel"
        user_mode = self.get_user_mode(nickname, channel)
        mode_symbol = self.get_mode_symbol(user_mode) if user_mode else ''
        self.id_label.setText( f"{mode_symbol}{nickname} | {channel}" + " ▷" )

    def update_users_label(self):
        try:
            if self.irc_client.is_away:
                away_text = f"You're Away"
                self.user_selector_label.setText(away_text)
                self.user_selector_label.setStyleSheet(users_label_style(self, "red"))
            else:
                user_num = len(self.irc_client.channel_users.get(self.irc_client.current_channel, []))

                if user_num == 0:
                    user_num = self.user_selector_list.count()

                back_text = f"Users ({user_num})"
                self.user_selector_label.setText(back_text)
                self.user_selector_label.setStyleSheet(users_label_style(self, self.window_fg))

        except AttributeError as e:
            logging.error(f"AttributeError in update_users_label: {e}")
            return
        except Exception as e:
            logging.error(f"Exception in update_users_label: {e}")
            return

    def update_channel_label(self):
        if getattr(self, "channel_list_place", "side") == "tree":  # The tree lists every server's
            channel_num = sum(len(client.joined_channels) for client in self.clients.values())
        else:
            channel_num = len(self.irc_client.joined_channels)
        label_text = f"Channels ({channel_num})"
        self.channel_selector_label.setText(label_text)

    def highlight_away_users(self):
        try:
            # Loop through the items in the user_selector_list
            for index in range(self.user_selector_list.count()):
                # Get the user from the listbox
                user_item = self.user_selector_list.item(index)
                if not user_item:
                    continue  # If the item is not found, skip it

                # Get the user name
                user = user_item.text()
                modes_to_strip = ''.join(self.irc_client.mode_values)
                strip_user = user.lstrip(modes_to_strip)

                # Check if the user is in the away_users_dict
                if strip_user in self.irc_client.away_users_dict:
                    # Change the foreground color 
                    user_item.setForeground(QColor(self.list_user_away_fg))
                else:
                    # Reset the foreground color 
                    user_item.setForeground(QColor(self.list_user_fg))

            # Update the UI to reflect changes
            self.user_selector_list.update()

        except Exception as e:
            logging.error(f"Exception in highlight_away_users: {e}")

    def highlight_who_channels(self):
        try:
            if not hasattr(self, 'irc_client'):
                return
            if not hasattr(self.irc_client, 'activity_note_color') or not hasattr(self.irc_client, 'mention_note_color'):
                return
            # Loop through the items in the channel list
            for index in range(self.channel_selector_list.count()):
                # Get the channel item from the list
                channel_item = self.channel_selector_list.item(index)
                if not channel_item:
                    continue  # Skip if the item is not found

                # Get the channel name (assuming item text is the channel name)
                channel = channel_item.text()

                current_bg_color = channel_item.background().color().name()
                preserve_colors = [self.irc_client.activity_note_color, self.irc_client.mention_note_color]

                # A channel still waiting for its WHO is dimmed
                waiting = channel not in self.irc_client.cap_who_for_chan
                channel_item.setForeground(QColor(self.list_channel_needwho_fg if waiting else self.list_channel_fg))

                # Activity and mention marks stay. The open channel keeps its selected background.
                if current_bg_color in preserve_colors:
                    continue
                if channel != getattr(self.irc_client, "current_channel", None):
                    channel_item.setBackground(QColor(self.list_bg))
                elif current_bg_color != QColor(self.list_channel_select_bg).name():
                    channel_item.setBackground(QColor(self.list_channel_current_bg))

        except Exception as e:
            logging.error(f"Exception in highlight_who_channels: {e}")

    # Utility
    def get_mode_symbol(self, modes):
        """Return the combined symbols for a list of modes. The client owns the logic."""
        return self.irc_client.get_mode_symbol(modes)

    def get_user_mode(self, user, channel):
        """Return the user's modes for the channel, highest rank first, or [] when the option is off."""
        return self.irc_client.get_user_mode(user, channel)
