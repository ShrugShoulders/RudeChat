#!/usr/bin/env python3
"""Small IRC text helpers that need no socket and no GUI, so they can be tested on their own."""
from datetime import datetime, timezone

# Characters that case-fold together under each CASEMAPPING value from ISUPPORT.
_ASCII = {ord(c): ord(c.lower()) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
_STRICT_RFC1459 = {**_ASCII, ord("["): ord("{"), ord("]"): ord("}"), ord("\\"): ord("|")}
_RFC1459 = {**_STRICT_RFC1459, ord("^"): ord("~")}
_CASEMAPS = {"ascii": _ASCII, "strict-rfc1459": _STRICT_RFC1459, "rfc1459": _RFC1459}

DEFAULT_PREFIXES = "~&@%+"


def casefold(text, mapping="rfc1459"):
    """Fold a nickname or channel name the way the server does. Unknown mappings count as rfc1459."""
    return text.translate(_CASEMAPS.get((mapping or "").lower(), _RFC1459))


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
