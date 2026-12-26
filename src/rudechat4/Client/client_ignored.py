"""Ignored users. Their messages are kept in the history but not shown, so that unignoring brings them
back where they were. Mixed into ``RudeChatClient``."""
import re
from datetime import datetime

from rudechat4.Client import rude_ircutil

_MARK = "\x1e"  # Sets a line's sender apart from its text in the history file

# Who said a stored line: "<@nick> text", "* nick text" or "-nick- text", after an optional time
_SAID_BY = re.compile(r"(?:\[[^\]]*\] )?(?:<[~&@%+!]*([^\s<>~&@%+!]+)> |\* (\S+) |-(\S+?)- )")


class ChatLine(str):
    """A stored line that knows who sent it. It is the line's text everywhere else.

    ``source`` is ``nick!user@host``. ``unseen`` is True when it arrived while its sender was ignored.
    """

    def __new__(cls, text, source='', unseen=False):
        line = super().__new__(cls, text)
        line.source, line.unseen = source, unseen
        return line


def pack_line(line):
    """A line as the history file holds it."""
    source = getattr(line, 'source', '')
    if not source:
        return line
    return f"{line}{_MARK}{source}{_MARK + 'unseen' if line.unseen else ''}"


def unpack_line(text):
    """The line a history file entry holds."""
    if not isinstance(text, str) or _MARK not in text:
        return text
    body, source, *flags = text.split(_MARK)
    return ChatLine(body, source, 'unseen' in flags)


class IgnoredMixin:
    """Which stored lines are hidden, and what happens when the ignore list changes."""

    HIDDEN_KEPT = 800      # Hidden lines kept per tab, so someone ignored can't use ever more memory

    line_sources = None    # Folded nick -> the nick!user@host their last message came from

    def note_source(self, tokens):
        """Remember who sent a message, so the line stored for it can say so."""
        if tokens.hostmask and tokens.hostmask.username:
            if self.line_sources is None:
                self.line_sources = {}
            self.line_sources[self.casefold(tokens.hostmask.nickname)] = str(tokens.hostmask)

    def source_of(self, nickname):
        return (self.line_sources or {}).get(self.casefold(nickname), '')

    def chat_line(self, sender, text):
        """``text`` as a line from ``sender``, for the history."""
        return ChatLine(text, self.source_of(sender))

    def old_source(self, line):
        """The sender of a line that doesn't record one, such as a line saved by an earlier version: the nick
        it shows, with that nick's address if we have seen it. Without one only a ``nick!*@*`` mask fits."""
        said = _SAID_BY.match(self.plain(line))
        if not said:
            return ''
        nick = next(name for name in said.groups() if name)
        source = self.source_of(nick)
        if source:
            return source
        userhost = self.known_userhost(nick)
        return f"{nick}!{userhost[0]}@{userhost[1]}" if userhost else f"{nick}!\0@\0"

    def record_old_senders(self):
        """Write the sender into older lines from someone now ignored, so they stay hidden after that person
        leaves and after a restart."""
        for lines in self.channel_messages.get(self.server, {}).values():
            for index, line in enumerate(lines):
                if not getattr(line, 'source', ''):
                    source = self.old_source(line)
                    if source and '\0' not in source and self.should_ignore_sender(source):
                        lines[index] = ChatLine(line, source)

    def is_hidden(self, line):
        if not self.ignore_list or line is None:
            return False
        source = getattr(line, 'source', '') or self.old_source(line)
        return bool(source) and self.should_ignore_sender(source)

    def visible_lines(self, lines):
        """The lines to draw: all but those from someone ignored."""
        if not self.ignore_list:
            return lines
        return [line for line in lines if not self.is_hidden(line)]

    def trimmed(self, lines, keep):
        """The newest ``keep`` lines that show, and the hidden ones among them."""
        if len(lines) <= keep:
            return lines
        kept, shown, hidden = [], 0, 0
        for line in reversed(lines):
            if self.is_hidden(line):
                hidden += 1
                if hidden > self.HIDDEN_KEPT:
                    continue
            else:
                shown += 1
            kept.append(line)
            if shown == keep:
                break
        return kept[::-1]

    def store_ignored_message(self, tokens):
        """Keep a PRIVMSG from someone ignored. Nothing is drawn, logged, highlighted or announced."""
        if len(tokens.params) < 2 or not tokens.hostmask:
            return
        sender, text = tokens.hostmask.nickname, tokens.params[1]
        target = rude_ircutil.strip_statusmsg(tokens.params[0], self.statusmsg, self.chantypes)
        action = text.startswith('\x01')
        if action:
            if text[1:7].upper() != 'ACTION':
                return  # A CTCP request is not chat, and gets no answer
            text = text[7:].rstrip('\x01').lstrip(' ')
        tab = self.dm_name(sender) if self.is_direct_message(target) else target
        self.note_source(tokens)
        self.note_msgid(tab, tokens)
        stamp = self.message_time(tokens).strftime('[%H:%M:%S] ') if self.use_time_stamp else ''
        body = self.color_message_mentions(tab, text if action else self.green_texter(self.replace_incoming_emojis(text)))
        name = self.ansi_color_nickname(sender)
        if action:
            line = f"{stamp}* {name} {body}\n"
        else:
            user_mode = self.get_user_mode(sender, target)
            line = f"{stamp}<{self.get_mode_symbol(user_mode) if user_mode else ''}{name}> {body}\n"
        self.store_hidden(tab, line, str(tokens.hostmask))

    def store_hidden(self, tab, line, source):
        stored = self.history_for(tab)
        stored.append(ChatLine(line, source, unseen=True))
        self.link_line(source.split('!')[0], stored[-1])

    async def apply_ignore_change(self):
        """Redraw this server's chats after the ignore list changed, and open a private chat that has
        messages which arrived while its sender was ignored and now show."""
        self.record_old_senders()
        for name, lines in list(self.channel_messages.get(self.server, {}).items()):
            if (name in self.joined_channels or self.is_channel(name) or self.is_info_tab(name)
                    or name.startswith('=')):
                continue
            if any(getattr(line, 'unseen', False) and not self.is_hidden(line) for line in lines):
                await self.ensure_dm_tab(name)
        for (server, _), (_, window) in list(self.gui.pop_out_windows.items()):
            if server == self.server_name:
                window.redraw()
        current = self.current_channel
        if current in self.joined_channels and self.is_displayed():
            self.gui.redraw_chat(current)
