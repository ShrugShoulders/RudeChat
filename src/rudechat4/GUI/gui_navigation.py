"""Choosing the server and channel that are shown. Mixed into ``RudeGui``."""
import logging

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QColor


class NavigationMixin:
    """Choosing the server and channel that are shown."""

    def cycle_channel_selection_up(self):
        count = self.channel_selector_list.count()
        if count == 0:
            return 

        current_index = -1
        current_channel = self.irc_client.current_channel

        if current_channel:
            for i in range(count):
                item = self.channel_selector_list.item(i)
                if item.text() == current_channel:
                    current_index = i
                    break

        # Move to previous index
        previous_index = (current_index - 1 + count) % count

        self.channel_selector_list.scrollToItem(self.channel_selector_list.item(previous_index))

        # Simulate a click on previous item
        self.the_force_click(previous_index)

    def cycle_channel_selection_down(self):
        count = self.channel_selector_list.count()
        if count == 0:
            return 

        current_index = -1
        current_channel = self.irc_client.current_channel

        if current_channel:
            for i in range(count):
                item = self.channel_selector_list.item(i)
                if item.text() == current_channel:
                    current_index = i
                    break

        # Move to next index
        next_index = (current_index + 1) % count

        self.channel_selector_list.scrollToItem(self.channel_selector_list.item(next_index))

        # Simulate a click on next item
        self.the_force_click(next_index)

    def cycle_server_selection(self):
        count = self.server_selector_box.count()
        if count == 0:
            return

        current_index = self.server_selector_box.currentIndex()

        # Move to next index
        next_index = (current_index + 1) % count

        # Select and scroll to next item
        self.server_selector_box.setCurrentIndex(next_index)

        self.on_server_change(None)

    def select_first_server(self, keep_view=False):
        """Select the first server. With ``keep_view`` the chat view is left as it is (the start-up screen)."""
        server_count = self.server_selector_box.count()
        index_server = 0

        if server_count > 0:
            if keep_view:
                self.server_selector_box.blockSignals(True)  # The change signal would redraw the view too
            self.server_selector_box.setCurrentIndex(index_server)
            self.server_selector_box.blockSignals(False)

            self.on_server_change(None, keep_view=keep_view)
            return

    def get_channel_selector_items(self) -> list[str]:
        return [self.channel_selector_list.item(i).text() for i in range(self.channel_selector_list.count())]

    def force_click(self, channel=None):
        if channel and self.channel_selector_list.count() > 0:
            for index in range(self.channel_selector_list.count()):
                item = self.channel_selector_list.item(index)
                if item.text() == channel:
                    self.channel_selector_list.setCurrentItem(item)
                    self.channel_selector_list.setFocus()
                    self.on_channel_click()
                    break
        else:
            if self.channel_selector_list.count() > 0:
                first_item = self.channel_selector_list.item(0)
                self.channel_selector_list.setCurrentItem(first_item)
                self.channel_selector_list.setFocus()
                self.on_channel_click()

    def pop_out_return(self, channel):
        self.force_click(channel)

    # Event Handling
    def on_server_change(self, event, keep_view=False):
        # Get the selected server name and its index
        selected_server_index = self.server_selector_box.currentIndex()
        selected_server = self.server_selector_box.currentText()
        
        # Handle the case where the index is -1 (e.g., during QComboBox.clear())
        if selected_server_index == -1:
            return

        # Extract the clean server name
        clean_name = selected_server.split(" ")
        actual_server = clean_name[0]

        self.show_users_of(None)  # A change in the main chat shows its users

        # Replace self.irc_client with the client instance associated with the selected server.
        self.irc_client = self.clients.get(actual_server, None)

        # If the IRC client exists, which it will.
        if self.irc_client:
            # Set the property on the correct (new) client object
            self.irc_client.current_server = actual_server 
            
            # Set the server name in the RudeChatClient instance
            self.irc_client.set_server_name(actual_server)

            # Set the currently selected channel to None
            self.irc_client.current_channel = None

            # Set the GUI reference and update the GUI components
            self.irc_client.set_gui(self)
            self.irc_client.update_gui_channel_list()

            # Clear Widgets
            self.clear_topic_label()
            self.clear_user_list()
            if not keep_view:
                self.clear_text_widget()

                # Display the MOTD if available
                self.show_startup_art()
                self.irc_client.display_server_motd(actual_server)
            self.update_users_label()
            self.highlight_who_channels()
            self.update_channel_label()
            
            # Store the foreground and background colors for the selected server
            self.server_colors[selected_server_index] = {'fg': self.list_server_fg, 'bg': self.list_channel_current_bg}

            if self.previous_server_index is not None:
                if self.previous_server_index != selected_server_index:
                    # Check if the previous server color is not a mention or activity highlight before updating
                    prev_bg = self.server_colors.get(self.previous_server_index, {}).get('bg', '')
                    if prev_bg not in [self.irc_client.activity_note_color, self.irc_client.mention_note_color]:
                        self.server_colors[self.previous_server_index] = {'bg': self.list_bg, 'fg': self.list_server_fg}

        for server_index, colors in self.server_colors.items():
            # Check if the server_index is valid (index is within the current count)
            if server_index >= 0 and server_index < self.server_selector_box.count():
                # Get the stored foreground and background colors
                fg_color_str = colors.get('fg', self.list_server_fg)
                bg_color_str = colors.get('bg', self.list_bg)

                # Convert color strings to QColor objects
                fg_color = QColor(fg_color_str)
                bg_color = QColor(bg_color_str)
                
                # Set Foreground Color
                self.server_selector_box.setItemData(
                    server_index,
                    fg_color,
                    Qt.ItemDataRole.ForegroundRole  # The role for foreground color
                )
                
                # Set Background Color
                self.server_selector_box.setItemData(
                    server_index,
                    bg_color,
                    Qt.ItemDataRole.BackgroundRole  # The role for background color
                )

        # Update the previous_server_index to the currently selected server index
        self.previous_server_index = selected_server_index
        return

    def on_channel_click(self):
            try:
                # Get index of clicked item
                clicked_index = self.channel_selector_list.currentRow()
                
                # Ensure an item is actually selected/clicked
                clicked_channel_item = self.channel_selector_list.item(clicked_index)
                if clicked_channel_item is None:
                    return
                    
                clicked_channel_name = clicked_channel_item.text()
                self.show_users_of(None)  # A click in the channel list is about the main chat
                current_selected_channel = self.irc_client.current_channel

                # Ready to type, also when the channel clicked is the one already open
                self.text_field.setFocus()

                # Check if the channel is already selected
                if clicked_channel_name == current_selected_channel:
                    # Log the skip and return early
                    logging.debug(f"Channel {clicked_channel_name} is already active. Skipping switch.")
                    return 
                
                # Set background of currently selected channel back to default
                if current_selected_channel:
                    for i in range(self.channel_selector_list.count()):
                        if self.channel_selector_list.item(i).text() == current_selected_channel:
                            self.channel_selector_list.item(i).setBackground(QColor(self.list_bg))
                            break

                # Switch to the new channel
                self.switch_channel(clicked_channel_name)

                # Turn background blue
                self.channel_selector_list.item(clicked_index).setBackground(QColor(self.list_channel_current_bg))
                
                # Update other GUI elements
                self.highlight_away_users()
                self.update_users_label()

                # Remove the clicked channel from highlighted_channels dictionary
                if self.irc_client.server_name in self.irc_client.highlighted_channels:
                    server_highlighted_channels = self.irc_client.highlighted_channels[self.irc_client.server_name]
                    if clicked_channel_name in server_highlighted_channels:
                        del server_highlighted_channels[clicked_channel_name]

                QTimer.singleShot(110, self.scroll_on_channel_click)

            except AttributeError as e:
                logging.error(f"AttributeError in on_channel_click: {e}")
                return
            except Exception as e:
                logging.error(f"Exception in on_channel_click: {e}")

    def switch_channel(self, channel_name):
        try:
            server = self.irc_client.server  # Assume the server is saved in the irc_client object
        except AttributeError as e:
            logging.error(f"AttributeError in switch_channel: server assignment {e}")
            return

        # Clear the text window. The history arrives from the decoder thread after this returns, so the
        # view is pinned to the bottom until that batch is in, or it would stay at the top.
        self.clear_text_widget()
        self.pinned_generation = self.display_generation

        # Print the current channel topics dictionary

        is_channel = any(channel_name.startswith(prefix) for prefix in self.irc_client.chantypes)

        if is_channel:
            # It's a channel
            if server in self.irc_client.channel_messages:

                self.irc_client.current_channel = channel_name
                self.update_nick_channel_label()

                # Update topic label
                current_topic = self.channel_topics.get(self.irc_client.server_name, {}).get(channel_name, "N/A")
                self.topic_label.setText(f"Topic: {current_topic}")

                # Display the last messages for the current channel
                self.display_last_messages(channel_name, server_name=server)

                self.irc_client.update_gui_user_list(channel_name)

            else:
                self.insert_text_widget(f"Not a member of channel {channel_name}\n")

        else:
            self.clear_user_list()
            # Set current channel to the DM
            nickname = self.irc_client.nickname
            self.irc_client.current_channel = channel_name
            self.user_selector_list.addItem(nickname)
            self.user_selector_list.addItem(channel_name)
            self.update_nick_channel_label()

            # Display the last messages for the current DM
            self.display_last_messages(channel_name, server_name=server)

            # No topic for DMs
            self.topic_label.setText(f"{channel_name}", link_channels=False)

        self.update_users_label()  # The count over the list is for the chat just switched to

    def redraw_chat(self, channel_name):
        """Draw the chat on screen again from the history. The topic and user list are left as they are."""
        self.clear_text_widget()
        self.pinned_generation = self.display_generation
        self.display_last_messages(channel_name, server_name=self.irc_client.server)

    def refresh_private_chat(self):
        """Redraw the private chat on screen after the other person changed nickname."""
        name = self.irc_client.current_channel
        self.update_nick_channel_label()
        self.topic_label.setText(name, link_channels=False)
        self.clear_user_list()
        self.user_selector_list.addItem(self.irc_client.nickname)
        self.user_selector_list.addItem(name)
        self.highlight_away_users()
        self.update_users_label()
        self.redraw_chat(name)

    def the_force_click(self, index):
        # Set background of currently selected channel back to default
        current_selected_channel = self.irc_client.current_channel
        if self.log_on:
            logging.debug(f"the_force_click current_channel {current_selected_channel}")
        if current_selected_channel:
            for i in range(self.channel_selector_list.count()):
                item = self.channel_selector_list.item(i)  # Get the QListWidgetItem
                if item.text() == current_selected_channel:
                    # Reset background color to default
                    item.setBackground(QColor(self.list_bg))
                    break

        # Get index of clicked item
        clicked_index = index
        if self.log_on:
            logging.debug(f"Simulated Clicked Index: {clicked_index}")
        if clicked_index is not None and clicked_index >= 0:
            clicked_item = self.channel_selector_list.item(clicked_index)
            clicked_channel = clicked_item.text()
            self.channel_selector_list.scrollToItem(clicked_item)  # A tab may be off the end of the row
            if self.log_on:
                logging.debug(f"Clicked Channel: {clicked_channel}")

            self.switch_channel(clicked_channel)
            self.text_field.setFocus()
            # It has been seen, so its mark must not come back with the next look at this server
            self.irc_client.highlighted_channels.get(self.irc_client.server_name, {}).pop(clicked_channel, None)
            if self.log_on:
                logging.debug(f"Switching channels...")

            # Change background color of the clicked channel to blue
            if self.log_on:
                logging.debug(f"Recolor background hit")
            clicked_item.setBackground(QColor(self.list_channel_select_bg))
            self.highlight_away_users()
            self.update_users_label()
            if self.log_on:
                logging.debug(f"Finished with GUI update.")

            # Remove the clicked channel from highlighted_channels dictionary
            if self.irc_client.server_name in self.irc_client.highlighted_channels:
                server_highlighted_channels = self.irc_client.highlighted_channels[self.irc_client.server_name]
                if clicked_channel in server_highlighted_channels:
                    del server_highlighted_channels[clicked_channel]
            self.scroll_on_channel_click()
