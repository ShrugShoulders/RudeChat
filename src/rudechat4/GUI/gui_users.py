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

    listed_pane = None  # The split pane whose users are in the side pane, or None for the main chat's

    def follow_focus(self, _old, new):
        """Show the users of the chat you are in. Focus anywhere else, such as the user list, changes nothing."""
        if new is None:
            return
        for _channel, _window, ui in self.split_panes():
            if ui.form is new or ui.form.isAncestorOf(new):
                self.show_users_of(ui)
                return
        main_chat = self.chat_columns.widget(0)
        lists = (self.channel_selector_list, self.server_tree, self.server_selector_box)
        if main_chat.isAncestorOf(new) or any(widget is new or widget.isAncestorOf(new) for widget in lists):
            self.show_users_of(None)

    def show_users_of(self, ui):
        """Put a split pane's user list in the side pane, or the main chat's back with ``ui`` None.

        The pane's own list is moved there, so it stays up to date and its menu acts on the pane's server.
        """
        shown = self.listed_pane
        if ui is shown:
            return
        if shown is not None:
            shown.users_selector.insertWidget(1, shown.user_list)  # Home again, under its label
        self.listed_pane = ui
        if ui is None:
            self.user_selector_list.show()
        else:
            self.user_selector_list.hide()
            layout = self.user_selector_list.parentWidget().layout()
            layout.addWidget(ui.user_list)
            ui.user_list.show()
        self.update_users_label()

    def update_users_label(self):
        try:
            ui = self.listed_pane
            client = ui.irc_client if ui else self.irc_client
            channel = ui.channel if ui else client.current_channel
            shown_list = ui.user_list if ui else self.user_selector_list
            if client.is_away:
                away_text = f"You're Away"
                self.user_selector_label.setText(away_text)
                self.user_selector_label.setStyleSheet(users_label_style(self, "red"))
            else:
                user_num = len(client.channel_users.get(channel, []))

                if user_num == 0:
                    user_num = shown_list.count()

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
