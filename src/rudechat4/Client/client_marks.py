"""Read markers (``draft/read-marker``) and deleted messages (``draft/message-redaction``). Mixed into
``RudeChatClient``."""
import asyncio
import logging
import re
from datetime import datetime, timezone

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_ignored import ChatLine

READ_MARKER = 'draft/read-marker'
REDACTION = 'draft/message-redaction'


class MarksMixin:
    """How far you have read, kept by the server for all your devices, and messages taken back."""

    READ_MARKER_SECONDS = 3   # How often the tabs on screen are marked as read

    read_markers = None    # Folded tab -> the newest time (Unix) the server has as read
    markers_asked = None   # Private chats whose marker has been asked for on this connection

    def marks_reset(self):
        """Forget the markers of the last connection."""
        self.read_markers, self.markers_asked = {}, set()

    # --- read markers ---------------------------------------------------------------------------------------------

    @staticmethod
    def marker_time(stamp):
        """``timestamp=...`` with the milliseconds of the message, not one less through rounding."""
        milliseconds = round(stamp * 1000)
        when = datetime.fromtimestamp(milliseconds // 1000, tz=timezone.utc)
        return f"timestamp={when.strftime('%Y-%m-%dT%H:%M:%S')}.{milliseconds % 1000:03d}Z"

    def tabs_being_read(self):
        """The tabs of this server that are in front of you: in the active window."""
        active = QApplication.activeWindow()
        if active is None:
            return []
        tabs = []
        if self.current_channel and self.is_displayed() and self.gui.text_field.window() is active:
            tabs.append(self.current_channel)
        for (server, name), windows in list(self.gui.pop_out_windows.items()):
            if server == self.server_name and len(windows) > 1 and windows[1].window() is active:
                tabs.append(name)
        return tabs

    async def send_read_markers(self):
        """Tell the server how far the tabs on screen have been read, and ask about private chats once."""
        if READ_MARKER not in getattr(self, 'enabled_caps', ()) or not self.is_connected:
            return
        if self.read_markers is None:
            self.marks_reset()
        # The server sends a channel's marker when we join. A private chat's has to be asked for.
        for tab in list(self.joined_channels):
            key = self.casefold(tab)
            if (key not in self.markers_asked and not self.is_channel(tab) and not self.is_info_tab(tab)
                    and not tab.startswith(('=', '*'))):
                self.markers_asked.add(key)
                await self.send_message(f"MARKREAD {tab}")
        for tab in self.tabs_being_read():
            key = self.casefold(tab)
            newest = self.history_floor.get(key, 0)   # Only ever a time the server stamped
            if newest > self.read_markers.get(key, 0) + 0.0005:
                if await self.send_message(f"MARKREAD {tab} {self.marker_time(newest)}"):
                    self.read_markers[key] = newest

    async def read_marker_watcher(self):
        while self.loop_running:
            try:
                await asyncio.sleep(self.READ_MARKER_SECONDS)
                await self.send_read_markers()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"Error in read_marker_watcher: {e}")

    def prtcl_MARKREAD(self, tokens):
        """The server says how far a tab has been read, here or on another device."""
        if len(tokens.params) < 2 or not tokens.params[1].startswith('timestamp='):
            return   # '*': nothing has been read yet
        when = rude_ircutil.parse_server_time(tokens.params[1][len('timestamp='):])
        if when is None:
            return
        if self.read_markers is None:
            self.marks_reset()
        key, stamp = self.casefold(tokens.params[0]), when.timestamp()
        if stamp <= self.read_markers.get(key, 0):
            return
        self.read_markers[key] = stamp
        if stamp + 0.0005 >= self.history_floor.get(key, 0):
            self.clear_unread(tokens.params[0])

    def clear_unread(self, target):
        """Take the unread highlight off a tab."""
        key = self.casefold(target)
        tab = next((name for name in self.joined_channels if self.casefold(name) == key), None)
        if tab is None or self.highlighted_channels.get(self.server_name, {}).pop(tab, None) is None:
            return
        if self.is_displayed() and tab != self.current_channel:
            tabs = self.gui.channel_selector_list
            for index in range(tabs.count()):
                if tabs.item(index).text() == tab:
                    tabs.item(index).setBackground(QColor(self.gui.list_bg))

    # --- deleted messages -----------------------------------------------------------------------------------------

    _unlinked = None   # The remembered message whose line has not been stored yet

    def link_line(self, sender, line):
        """Note which stored line shows the message just remembered, so a deletion can find it."""
        record, self._unlinked = self._unlinked, None
        if record is not None and self.casefold(record['nick']) == self.casefold(sender):
            record['line'] = line

    def prtcl_REDACT(self, tokens):
        """``REDACT <target> <msgid> [reason]``: a message was deleted."""
        if len(tokens.params) < 2 or not tokens.hostmask:
            return
        target, msgid = tokens.params[0], tokens.params[1]
        by = tokens.hostmask.nickname
        if self.is_channel(target) or self.is_own_nick(by):
            tab = self.history_tab(target)
        else:
            tab = self.dm_name(by)
        reason = ' '.join(self.plain(tokens.params[2]).split()) if len(tokens.params) > 2 else ''
        self.redact(tab, msgid, by, reason)

    def redact(self, tab, msgid, by, reason=''):
        """Put a note where the message was. A msgid never seen here is ignored."""
        record = self.find_message(tab, msgid=msgid)
        if record is None:
            return
        self.recent_messages[self.casefold(tab)].remove(record)
        nick, text = record['nick'], ' '.join(self.plain(record['text']).split())
        note = f"\x0314(message deleted by {by}{f': {reason}' if reason else ''})\x0F"

        mentions = self.mentions.get(tab, [])
        mentions[:] = [entry for entry in mentions if not (text and nick in entry and text in self.plain(entry))]

        stored = self.channel_messages.get(self.server, {}).get(tab, [])
        line = record.get('line')
        index = next((i for i in range(len(stored) - 1, -1, -1) if stored[i] == line), None) if line else None
        if index is None:   # Scrolled out of the history that is kept
            self.show_tab_event(tab, f"\x0314* A message from {nick} was deleted by {by}\x0F\n")
            return
        stamp = re.match(r'\[[^\]]*\] ', stored[index])
        replacement = f"{stamp.group() if stamp else ''}<{self.ansi_color_nickname(nick)}> {note}\n"
        stored[index] = ChatLine(replacement, getattr(stored[index], 'source', ''))
        self.log_event(self.server_name, tab, f"{by} deleted a message from {nick}")

        window = self.pop_out_window(tab)
        if window is not None:   # A pop-out keeps what it has drawn, so it is told instead
            window.insert_text(f"\x0314* A message from {nick} was deleted by {by}\x0F")
        elif self.is_displayed() and self.casefold(tab) == self.casefold(self.current_channel or ''):
            self.gui.redraw_chat(tab)

    async def delete_message(self, tab, message, reason=''):
        """Ask the server to delete a message. It is removed here when the server sends the deletion back."""
        if REDACTION not in getattr(self, 'enabled_caps', ()):
            self.show_text("This server does not let messages be deleted.\n", store=False)
            return False
        return await self.send_message(f"REDACT {tab} {message['msgid']}" + (f" :{reason}" if reason else ""))

    async def cmd_delete(self, args, someone=False):
        """/delete [reason]: your last message in this tab. /deletefrom <nick> [reason]: the last one from nick."""
        tab = self.sendable_channel()
        if tab is None:
            return
        if someone and len(args) < 2:
            self.show_text("Usage: /deletefrom <nick> [reason]\n", store=False)
            return
        message = self.find_message(tab, nick=args[1]) if someone else self.find_message(tab, own=True)
        if message is None:
            self.show_text("No message to delete here that the server gave an id.\n", store=False)
            return
        first = 2 if someone else 1
        reason = rude_ircutil.text_after(args, first) if len(args) > first else ''
        await self.delete_message(tab, message, reason)
