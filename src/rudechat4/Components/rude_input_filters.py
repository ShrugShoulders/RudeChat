#!/usr/bin/env python3
"""Key handling shared by the main window and the pop-out windows' message boxes."""
import logging

from PyQt6.QtCore import QEvent, QObject, Qt

# Slash commands the TAB key completes. Keep in step with ``command_parser``.
COMMAND_LIST = [
    'join', 'query', 'cq', 'quote', 'mentions', 'away', 'back', 'msg', 'ctcp', 'mode', 'who', 'whois', 'part', 'time',
    'me', 'list', 'sw', 'topic', 'names', 'banlist', 'nick', 'ping', 'quit', 'help', 'fortune', 'cowsay', 'ignore',
    'unignore', 'kick', 'invite', 'clear', 'mac', 'notice', 'connect', 'disconnect', 'reconnect', 'detach', 'attach', 'znc', 'watch', 'broadcast',
    'logs', 'fortunes', 'macros', 'swhois', 'mock', 'dcc', 'saslkey', 'caps', 'cancel', 'op', 'deop', 'voice', 'devoice',
    'ban', 'unban', 'kickban', 'knock', 'scrollback', 'chathistory', 'reply', 'react', 'unreact', 'motd', 'lusers', 'admin', 'info', 'version', 'stats', 'search', 'oper',
    'invitelist', 'exceptlist', 'quietlist', 'sounds'
]


class TabEventFilter(QObject):
    """Complete a slash command or a nickname when TAB is pressed in a message box.

        ``field`` is the QLineEdit and ``user_list`` the QListWidget that holds the nicknames.
        ``get_client`` returns the client whose mode prefixes to strip, and ``get_terminator``
        returns the text added after a nickname at the start of a line. Both are called on each
        press, so a pop-out always uses its own server's client, not the one on screen.
    """
    def __init__(self, field, user_list, get_client, get_terminator, command_list=COMMAND_LIST):
        super().__init__(field)
        self.field = field
        self.user_list = user_list
        self.get_client = get_client
        self.get_terminator = get_terminator
        self.command_list = command_list

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Tab:
            if getattr(self.field, 'emoji_popup_active', lambda: False)():
                return False  # The entry takes the highlighted emoji
            self.handle_tab_complete()
            return True  # Block TAB behavior
        return super().eventFilter(obj, event)

    def handle_tab_complete(self):
        try:
            current_text = self.field.text()
            cursor_pos = self.field.cursorPosition()

            # Find the last word before the cursor
            before_cursor = current_text[:cursor_pos]
            last_word = before_cursor.split()[-1] if before_cursor.split() else ""
            is_first_word = before_cursor == last_word

            if not last_word:
                return

            # Only complete a command if it starts with '/' AND the last word is the command itself
            if current_text.startswith('/') and is_first_word:
                command_input = last_word.lstrip('/')
                matched_command = self.find_closest_match(command_input, self.command_list)

                if matched_command:
                    prefix = before_cursor[:-len(last_word)]
                    new_text = prefix + '/' + matched_command + " "
                    new_text += current_text[cursor_pos:]  # Preserve text after cursor

                    self.field.setText(new_text)
                    self.field.setCursorPosition(len(prefix) + 1 + len(matched_command) + 1)
                return

            user_list = [self.user_list.item(i).text() for i in range(self.user_list.count())]
            matched_name = self.find_closest_match(last_word, user_list)

            # Replace the last word with the matched nickname
            if matched_name:
                terminator = self.get_terminator()
                prefix = before_cursor[:-len(last_word)]
                new_text = prefix + matched_name

                if current_text.lstrip().startswith(last_word):
                    new_text += f"{terminator} "
                    new_cursor_pos = len(prefix) + len(matched_name) + len(terminator) + 1
                else:
                    new_text += " "
                    new_cursor_pos = len(prefix) + len(matched_name) + 1

                new_text += current_text[cursor_pos:]  # Preserve text after cursor

                self.field.setText(new_text)
                self.field.setCursorPosition(new_cursor_pos)
        except Exception as e:
            logging.error(f"Error in TabEventFilter.handle_tab_complete: {e}")

    def find_closest_match(self, input_text, user_list):
        """Return the first entry that starts with input_text (case insensitive), without mode prefixes."""
        input_text = input_text.lower()
        modes_to_strip = ''.join(self.get_client().mode_values)

        matches = [user for user in user_list if user.lstrip(modes_to_strip).lower().startswith(input_text)]
        if not matches:
            return None
        return matches[0].lstrip(modes_to_strip)


class ArrowKeyEventFilter(QObject):
    """Call ``show_previous`` on UP and ``show_next`` on DOWN while ``field`` has focus."""
    def __init__(self, field, show_previous, show_next):
        super().__init__(field)
        self.field = field
        self.show_previous = show_previous
        self.show_next = show_next

    def eventFilter(self, obj, event):
        if obj == self.field and event.type() == QEvent.Type.KeyPress:
            if getattr(self.field, 'emoji_popup_active', lambda: False)():
                return False  # The arrow keys move through the emoji list
            if event.key() == Qt.Key.Key_Up:
                self.show_previous()
                return True
            elif event.key() == Qt.Key.Key_Down:
                self.show_next()
                return True
        return super().eventFilter(obj, event)
