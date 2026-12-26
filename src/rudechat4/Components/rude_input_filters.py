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
    'ban', 'unban', 'kickban', 'knock', 'scrollback', 'chathistory', 'reply', 'react', 'unreact', 'delete', 'deletefrom', 'motd', 'lusers', 'admin', 'info', 'version', 'stats', 'search', 'oper',
    'invitelist', 'exceptlist', 'quietlist', 'sounds', 'split', 'unsplit'
]


class TabEventFilter(QObject):
    """Complete a slash command or a nickname when TAB is pressed in a message box.

        When several names match, each further TAB shows the next one and Shift+TAB the one before, until
        the box is edited or the cursor moves.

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
        self.last = None  # What the last TAB wrote, while its matches can still be cycled

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Tab:
            if getattr(self.field, 'emoji_popup_active', lambda: False)():
                return False  # The entry takes the highlighted emoji
            self.handle_tab_complete()
            return True  # Block TAB behavior
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Backtab and self.cycling():
            self.handle_tab_complete(step=-1)  # Shift+Tab goes back through the matches
            return True
        return super().eventFilter(obj, event)

    def cycling(self):
        """True while the box still holds what the last TAB wrote, so the next TAB moves to the next match."""
        last = self.last
        return bool(last) and self.field.text() == last['text'] and self.field.cursorPosition() == last['cursor']

    def handle_tab_complete(self, step=1):
        """Complete the word before the cursor. With several matches, each further TAB shows the next one."""
        try:
            if self.cycling():
                last = self.last
                last['index'] = (last['index'] + step) % len(last['matches'])
                self.write(last)
                return

            self.last = None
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
                matches = self.all_matches(last_word.lstrip('/'), self.command_list)
                kind = 'command'
            else:
                user_list = [self.user_list.item(i).text() for i in range(self.user_list.count())]
                matches = self.all_matches(last_word, self.recent_first(user_list))
                kind = 'nick'
            if not matches:
                return

            self.last = {
                'matches': matches, 'index': 0, 'kind': kind,
                'prefix': before_cursor[:-len(last_word)], 'suffix': current_text[cursor_pos:],
                'at_start': current_text.lstrip().startswith(last_word),
            }
            self.write(self.last)
            if len(matches) == 1:
                self.last = None  # Nothing to cycle through
        except Exception as e:
            self.last = None
            logging.error(f"Error in TabEventFilter.handle_tab_complete: {e}")

    def write(self, last):
        """Put the match ``last['index']`` in the box and remember what was written."""
        name = last['matches'][last['index']]
        prefix = last['prefix']
        if last['kind'] == 'command':
            text = prefix + '/' + name + " "
        elif last['at_start']:
            text = prefix + name + f"{self.get_terminator()} "
        else:
            text = prefix + name + " "
        cursor = len(text)
        self.field.setText(text + last['suffix'])
        self.field.setCursorPosition(cursor)
        last['text'], last['cursor'] = self.field.text(), self.field.cursorPosition()

    def recent_first(self, names):
        """``names`` with the people who spoke last in the channel on screen first, the rest in list order."""
        client = self.get_client()
        speakers = getattr(client, 'recent_speakers', None) or {}
        channel = getattr(client, 'current_channel', None)
        casefold = getattr(client, 'casefold', str.lower)
        recent = speakers.get(casefold(channel), []) if channel else []
        if not recent:
            return names
        modes = ''.join(client.mode_values)
        rank = {casefold(name): place for place, name in enumerate(recent)}
        return sorted(names, key=lambda name: rank.get(casefold(name.lstrip(modes)), len(rank)))  # Stable: the rest keep their order

    def all_matches(self, input_text, candidates):
        """Every entry that starts with ``input_text`` (case insensitive), without mode prefixes, once each."""
        input_text = input_text.lower()
        modes_to_strip = ''.join(self.get_client().mode_values)
        found = []
        for entry in candidates:
            name = entry.lstrip(modes_to_strip)
            if name.lower().startswith(input_text) and name not in found:
                found.append(name)
        return found

    def find_closest_match(self, input_text, user_list):
        """Return the first entry that starts with input_text (case insensitive), without mode prefixes."""
        matches = self.all_matches(input_text, user_list)
        return matches[0] if matches else None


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
