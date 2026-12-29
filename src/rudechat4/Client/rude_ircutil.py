#!/usr/bin/env python3
"""Small IRC text helpers that need no socket and no GUI, so they can be tested on their own."""
import codecs
from datetime import datetime, timezone
import logging
import re

def has_params(tokens, count):
    """True when the line has at least ``count`` parameters. A handler calls it before reading ``tokens.params[n]``.

    A server or bouncer that sends a line with too few (a bare ``PRIVMSG``) gets that line ignored and one warning
    that names the command and how many parameters came, never the text.
    """
    if len(tokens.params) >= count:
        return True
    logging.warning(f"Ignored {tokens.command} with {len(tokens.params)} parameter(s); it needs {count}.")
    return False


# Characters that case-fold together under each CASEMAPPING value from ISUPPORT.
_ASCII = {ord(c): ord(c.lower()) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
_STRICT_RFC1459 = {**_ASCII, ord("["): ord("{"), ord("]"): ord("}"), ord("\\"): ord("|")}
_RFC1459 = {**_STRICT_RFC1459, ord("^"): ord("~")}
_CASEMAPS = {"ascii": _ASCII, "strict-rfc1459": _STRICT_RFC1459, "rfc1459": _RFC1459}

DEFAULT_PREFIXES = "~&@%+"


# IRC has no declared character set. Nearly all of it is UTF-8, and what isn't comes from older clients that
# send Windows-1252 (Latin-1 with curly quotes and the euro sign). Used as the ``errors`` of a UTF-8 decoder.
LEGACY_FALLBACK = "rudechat-cp1252"


def _decode_legacy(error):
    """The bytes a UTF-8 decoder refused, read as Windows-1252. The five bytes it leaves undefined are dropped."""
    return error.object[error.start:error.end].decode("cp1252", errors="ignore"), error.end


codecs.register_error(LEGACY_FALLBACK, _decode_legacy)


def casefold(text, mapping="rfc1459"):
    """Fold a nickname or channel name the way the server does. Unknown mappings count as rfc1459."""
    return text.translate(_CASEMAPS.get((mapping or "").lower(), _RFC1459))


def mask_matches(mask, hostmask, mapping="rfc1459"):
    """True if ``hostmask`` fits ``mask``. Only ``*`` and ``?`` are wildcards.

    Brackets are plain characters, since they are legal in nicknames, and case folds the IRC way.
    """
    pattern = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in casefold(mask, mapping))
    return re.fullmatch(pattern, casefold(hostmask, mapping), re.DOTALL) is not None


_BAD_SERVER_NAME = re.compile(r'[\\/:*?"<>|\s\x00-\x1f]')
MAX_SERVER_NAME = 64  # The name is part of file names such as channel_messages_<name>.json, which have a limit.
# Windows keeps these for devices, with or without an extension, so a file of that name can't be made there.
_WINDOWS_DEVICES = frozenset({'con', 'prn', 'aux', 'nul', 'conin$', 'conout$'}
                             | {f'com{n}' for n in range(1, 10)} | {f'lpt{n}' for n in range(1, 10)})


def server_name_problem(name):
    """Why ``name`` can't be a server name, or None if it can.

    The name goes into file names such as ``channel_messages_<name>.json``, and a server is
    looked up by it, so it can't hold a path separator, a space or a character Windows forbids.
    """
    if not name:
        return "The server name can't be empty."
    if name.startswith('.'):
        return "The server name can't start with a dot."
    if _BAD_SERVER_NAME.search(name):
        return 'The server name can\'t contain spaces or any of \\ / : * ? " < > |'
    if len(name) > MAX_SERVER_NAME:
        return f"The server name can't be longer than {MAX_SERVER_NAME} characters."
    if name.endswith('.'):
        return "The server name can't end with a dot."
    if name.split('.', 1)[0].lower() in _WINDOWS_DEVICES:
        return "The server name can't be a name Windows keeps for devices, such as CON, NUL or COM1."
    return None


def split_channel_key(entry):
    """Split an auto-join entry such as ``#secret hunter2`` into ``(channel, key or None)``."""
    channel, _, key = (entry or "").strip().partition(" ")
    return channel, key.strip() or None


def parse_names_entry(raw, prefixes):
    """Split one entry of a 353 reply into ``(prefix symbols, nickname, user@host or '')``.

    With ``multi-prefix`` an entry carries every status symbol, highest first. With
    ``userhost-in-names`` it ends in ``!user@host``. Both are absent on a plain server.
    """
    prefixes = prefixes or DEFAULT_PREFIXES
    body = raw.lstrip(prefixes)
    symbols = raw[:len(raw) - len(body)]
    nickname, _, userhost = body.partition("!")
    return symbols, nickname, userhost


def parse_server_time(value):
    """Turn the ``time`` tag of the server-time capability into local time, or None if it is not valid."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).astimezone()
    except ValueError:
        return None


def strip_statusmsg(target, statusmsg, chantypes):
    """Drop the status prefix of a target such as ``@#channel``. Leaves anything else alone."""
    stripped = target.lstrip(statusmsg) if statusmsg else target
    if stripped != target and stripped and stripped[0] in chantypes:
        return stripped
    return target


def format_timestamp(value):
    """Show a Unix time from a ban, invite, exception or quiet list entry as UTC. Anything else comes back unchanged."""
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError, OverflowError, OSError):
        return value


def format_standard_reply(params):
    """Text for the parameters of FAIL, WARN or NOTE: ``<command> <code> [<context>...] :<description>``."""
    if not params:
        return ""
    if len(params) == 1:
        return params[0]
    return f"{' '.join(params[:-1])}: {params[-1]}"


_FORMATTING = re.compile(r"\x1b\[[0-9;]*m|\x03(?:\d{1,2}(?:,\d{1,2})?)?|[\x02\x0f\x11\x16\x1d\x1e\x1f]")


def strip_formatting(text):
    """Remove IRC formatting codes and the ANSI colour codes the client adds to nicknames."""
    return _FORMATTING.sub("", text)


def search_lines(lines, needle, limit=50):
    """Find lines that contain ``needle``, ignoring case and formatting.

    Returns ``(total, matches)``. ``matches`` holds the newest ``limit`` lines (all of them when ``limit`` is None), oldest first, as plain text.
    """
    needle = needle.lower()
    found = []
    for line in lines:
        plain = strip_formatting(line).strip()
        if needle in plain.lower():
            found.append(plain)
    return len(found), found if limit is None else found[-limit:]


_STAMP = re.compile(r"\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]")


def newest_matches(groups, limit=50):
    """Merge matches from several chats and keep the newest ``limit`` of them, oldest first.

    ``groups`` is a list of ``(label, lines)``, each ``lines`` oldest first. A result is its label, ``: ``
    and the line. Stored lines carry only a time of day, so a
    time that goes backwards inside one chat marks midnight, and each line is placed by how many
    midnights come after it in its own chat. A line without a time follows the line before it.
    Lines with equal times stay in the order the groups were given.
    """
    keyed = []
    for label, lines in groups:
        entries, previous, wraps = [], None, 0
        for line in lines:
            found = _STAMP.match(line)
            if found:
                hours, minutes, seconds = found.groups()
                seconds_of_day = int(hours) * 3600 + int(minutes) * 60 + int(seconds or 0)
                if previous is not None and seconds_of_day < previous:
                    wraps += 1
                previous = seconds_of_day
            entries.append((wraps, previous or 0, line))
        for wrap, seconds_of_day, line in entries:
            keyed.append(((wrap - wraps, seconds_of_day), f"{label}: {line}"))  # Midnights still to come, then time.
    keyed.sort(key=lambda item: item[0])  # Stable.
    return [line for _, line in keyed[-limit:]]


def join_within(prefix, items, limit):
    """Lines that start with ``prefix`` and hold ``items`` joined by commas, each line at most ``limit`` bytes.

    A single item longer than the limit still gets a line of its own.
    """
    lines, current = [], []
    for item in items:
        candidate = prefix + ",".join(current + [item])
        if current and len(candidate.encode("utf-8")) > limit:
            lines.append(prefix + ",".join(current))
            current = []
        current.append(item)
    if current:
        lines.append(prefix + ",".join(current))
    return lines


def chunked(items, size):
    """Split a list into pieces of at most ``size`` items."""
    size = max(1, size)
    return [items[i:i + size] for i in range(0, len(items), size)]


def capability_status(name, offered, enabled, requested):
    """Where one capability stands: enabled, waiting for an answer, offered, or not offered."""
    name = name.lower()
    if name in enabled:
        return "enabled"
    if name in requested:
        return "requested, the server has not answered"
    if name in offered:
        return "offered by the server, not requested"
    return "not offered by this server"


def capability_report(offered, enabled, requested, name=None):
    """The lines ``/caps`` shows. ``offered`` maps a capability to its value, the rest are sets of names.

        With ``name`` it is one line about that capability. Without it, the capabilities in three groups.
    """
    if name:
        value = offered.get(name.lower())
        text = f"{name.lower()}: {capability_status(name, offered, enabled, requested)}"
        return [text + (f" (value: {value})" if value else "")]
    if not offered and not enabled:
        return ["No capabilities yet. Connect to a server first. A server that does not know CAP lists none."]
    waiting = sorted(requested - enabled)
    unused = sorted(cap for cap in offered if cap not in enabled and cap not in requested)

    def show(caps):
        return ", ".join(f"{cap}={offered[cap]}" if offered.get(cap) else cap for cap in caps)

    lines = [f"Capabilities: {len(enabled)} enabled, {len(waiting)} waiting for an answer, {len(unused)} offered but not requested."]
    lines.append("Enabled: " + (show(sorted(enabled)) or "none"))
    if waiting:
        lines.append("Requested, no answer yet: " + show(waiting))
    if unused:
        lines.append("Offered, not requested: " + show(unused))
    return lines


_LINE_BREAKS = re.compile(r"\r\n|[\r\n\u2028\u2029]")


def split_input_lines(text):
    """Split typed or pasted text at its line breaks (CRLF, CR, LF) and drop the blank lines.

        ``str.splitlines`` is not used: it also splits on 0x1C to 0x1E, 0x0B, 0x0C and 0x85, and 0x1D and
        0x1E are the IRC italic and strike-through codes.
    """
    return [line for line in _LINE_BREAKS.split(text) if line.strip()]


def split_by_bytes(text, limit):
    """Cut ``text`` into pieces of at most ``limit`` UTF-8 bytes, never inside a character.

    A piece ends at the last space that leaves it at least half full, so words stay whole, and that
    space is dropped. A word longer than the limit is cut where it must be.
    """
    limit = max(4, limit)  # Room for the longest character.
    data = text.encode("utf-8")
    pieces = []
    while len(data) > limit:
        cut = limit
        while cut > 0 and (data[cut] & 0xC0) == 0x80:  # Back off a continuation byte.
            cut -= 1
        space = data.rfind(b" ", 0, cut + 1)
        if space >= cut // 2 and space > 0:
            pieces.append(data[:space].decode("utf-8"))
            data = data[space + 1:]
        else:
            pieces.append(data[:cut].decode("utf-8"))
            data = data[cut:]
    if data:
        pieces.append(data.decode("utf-8"))
    return pieces


# A line is at most 512 bytes, or about 8700 with message tags. A buffer with no line break in
# this many characters is not IRC, so it is dropped instead of growing without limit.
MAX_UNTERMINATED_CHARS = 65536


def split_line(buffer):
    """Take the first line off ``buffer``. Returns ``(line, rest)``, or None while no line is complete.

    A line ends at LF or CRLF. The RFC says CRLF, but a bouncer, bridge or older server may send a bare LF.
    """
    if "\n" not in buffer:
        return None
    line, rest = buffer.split("\n", 1)
    return line.rstrip("\r"), rest


def drop_runaway(buffer):
    """Return ``buffer``, or an empty string when it is over the limit with no line break in it."""
    if len(buffer) > MAX_UNTERMINATED_CHARS and "\n" not in buffer:
        return ""
    return buffer


_WORD = re.compile(r"\s*\S+")


class CommandWords(list):
    """The words of a typed command, which also remembers the text they came from.

    It is a list of the words, so ``args[1]`` and ``len(args)`` work as usual. ``text_from(n)`` gives
    the text after the first ``n`` words exactly as it was typed, so a message sent through a command
    keeps its runs of spaces and tabs.
    """

    def __init__(self, text):
        super().__init__(text.split())
        self.text = text

    def text_from(self, count):
        position = 0
        for _ in range(count):
            found = _WORD.match(self.text, position)
            if not found:
                return ""
            position = found.end()
        return self.text[position:].strip(" \t\r\n")  # A bare strip() would remove some formatting codes


def text_after(args, count):
    """The text of ``args`` after its first ``count`` words. Spacing is kept when ``args`` came from a typed command."""
    if isinstance(args, CommandWords):
        return args.text_from(count)
    return " ".join(args[count:])
