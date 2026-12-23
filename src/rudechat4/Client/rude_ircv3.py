#!/usr/bin/env python3
"""Pieces of IRCv3 that need no socket and no GUI, so they can be tested on their own.

Message tags, ``labeled-response`` labels, ``sts`` policies, the ``chathistory`` command lines and the ``typing``
client tag. The client mixins in this folder call these and do the sending, the drawing and the saving.
"""
from rudechat4.Util.digits import is_digits
import json
import os
import re
import time
from collections import OrderedDict
from datetime import datetime, timezone

# --- Message tags ----------------------------------------------------------------------------------------------

_TAG_ESCAPES = {";": "\\:", " ": "\\s", "\\": "\\\\", "\r": "\\r", "\n": "\\n"}


def escape_tag_value(value):
    """A tag value as it goes on the wire: ``;``, space, backslash, CR and LF are escaped."""
    return "".join(_TAG_ESCAPES.get(char, char) for char in str(value))


def tag_prefix(tags):
    """``@key=value;key2 `` for a dict of tags, ready to put in front of a line. Empty when there are none.

    A value of None or "" is sent as a bare key. Keys are taken as they are: callers use fixed names.
    """
    if not tags:
        return ""
    parts = []
    for key, value in tags.items():
        parts.append(key if value in (None, "") else f"{key}={escape_tag_value(value)}")
    return "@" + ";".join(parts) + " "


def parse_cap_value(value):
    """The ``key=value,key`` list a capability such as ``sts`` or an ISUPPORT token carries, as a dict.

    A key with no ``=`` maps to "". Later duplicates win.
    """
    result = {}
    for item in (value or "").split(","):
        if item:
            key, _, val = item.partition("=")
            result[key] = val
    return result


def client_tag_allowed(clienttagdeny, tag):
    """True when ``+tag`` may be sent, going by the ``CLIENTTAGDENY`` ISUPPORT value (``None`` means the token is absent).

    ``*`` denies every client tag, a name denies that one and ``-name`` allows it again, so ``*,-typing`` allows
    only the typing tag. ``tag`` is given without the leading ``+``.
    """
    if not clienttagdeny:
        return True
    denied = False
    for item in clienttagdeny.split(","):
        item = item.strip()
        if item == "*":
            denied = True
        elif item == tag:
            return False
        elif item == f"-{tag}":
            return True
    return not denied


# --- labeled-response ---------------------------------------------------------------------------------------------

class Labels:
    """The labels of commands sent and not yet answered, so a reply can be tied to the command that caused it."""

    TIMEOUT = 120      # Seconds a label is remembered. A server that never answers must not grow the table.
    MAX_PENDING = 256

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.counter = 0
        self.pending = OrderedDict()   # label -> {'command', 'target', 'sent'}

    def new(self, command, target=None):
        """A fresh label for ``command`` (for example ``JOIN #chat``). Short, and unique within the connection."""
        self.expire()
        self.counter += 1
        label = f"rc{self.counter:x}"
        if len(self.pending) >= self.MAX_PENDING:
            self.pending.popitem(last=False)
        self.pending[label] = {"command": command, "target": target, "sent": self.clock()}
        return label

    def get(self, label):
        """What was sent with ``label``, or None when it is unknown, answered or too old."""
        self.expire()
        return self.pending.get(label)

    def done(self, label):
        """Forget ``label``. Returns what was sent with it, or None."""
        return self.pending.pop(label, None)

    def expire(self):
        now = self.clock()
        for label in [name for name, info in self.pending.items() if now - info["sent"] > self.TIMEOUT]:
            del self.pending[label]

    def clear(self):
        self.pending.clear()


# --- sts ------------------------------------------------------------------------------------------------------

def parse_sts(value):
    """Read the value of the ``sts`` capability: ``{'port': int or None, 'duration': int or None, 'preload': bool}``.

    A port outside 1 to 65535 and a duration that is not a whole number of seconds are dropped, as if absent.
    """
    items = parse_cap_value(value)
    port = duration = None
    if is_digits(items.get("port", "")) and 1 <= int(items["port"]) <= 65535:
        port = int(items["port"])
    if is_digits(items.get("duration", "")):
        duration = int(items["duration"])
    return {"port": port, "duration": duration, "preload": "preload" in items}


class StsStore:
    """Strict transport security policies, kept in a JSON file: host -> the secure port and when the policy ends.

    A host with a live policy must be connected to over TLS, on the port that was used when the policy was saved.
    """

    def __init__(self, path, clock=time.time):
        self.path = path
        self.clock = clock
        self.policies = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        policies = {}
        if isinstance(data, dict):
            for host, info in data.items():
                if (isinstance(host, str) and isinstance(info, dict) and isinstance(info.get("port"), int)
                        and isinstance(info.get("expires"), (int, float))):
                    policies[host] = {"port": info["port"], "expires": float(info["expires"])}
        return policies

    def _save(self):
        from rudechat4.Util.atomic_write import make_private_dir, write_text_atomically_sync
        make_private_dir(os.path.dirname(self.path) or ".")
        write_text_atomically_sync(self.path, json.dumps(self.policies, indent=2, sort_keys=True), private=True)

    @staticmethod
    def key(host):
        return (host or "").strip().lower().rstrip(".")

    def policy(self, host):
        """``{'port', 'expires'}`` for a host with a live policy, else None. An ended policy is dropped."""
        host = self.key(host)
        info = self.policies.get(host)
        if info is None:
            return None
        if info["expires"] <= self.clock():
            del self.policies[host]
            self._save()
            return None
        return dict(info)

    def remember(self, host, port, duration):
        """Save or refresh a policy. A duration of 0 removes it. Returns True when the file changed."""
        host = self.key(host)
        if not host:
            return False
        if duration <= 0:
            return self.forget(host)
        self.policies[host] = {"port": int(port), "expires": self.clock() + duration}
        self._save()
        return True

    def forget(self, host):
        if self.policies.pop(self.key(host), None) is None:
            return False
        self._save()
        return True


# --- chathistory ----------------------------------------------------------------------------------------------

CHATHISTORY_CAPS = ("chathistory", "draft/chathistory")   # The ratified name first, then the draft one.
CHATHISTORY_BATCHES = ("chathistory", "draft/chathistory")
CHATHISTORY_TARGETS_BATCHES = ("chathistory-targets", "draft/chathistory-targets")


def timestamp_ref(when):
    """A ``timestamp=`` message reference for a time (a datetime or a Unix time), in UTC with milliseconds."""
    if not isinstance(when, datetime):
        when = datetime.fromtimestamp(float(when), tz=timezone.utc)
    when = when.astimezone(timezone.utc)
    return f"timestamp={when.strftime('%Y-%m-%dT%H:%M:%S')}.{when.microsecond // 1000:03d}Z"


def msgid_ref(msgid):
    return f"msgid={msgid}"


def chathistory_line(subcommand, target, *refs, limit):
    """One ``CHATHISTORY`` line. ``refs`` are the message references (``*``, ``msgid=...``, ``timestamp=...``).

    ``TARGETS`` has no target of its own: it takes two timestamps and a limit, so pass the target as None.
    """
    subcommand = subcommand.upper()
    parts = ["CHATHISTORY", subcommand]
    if target is not None:
        parts.append(target)
    parts.extend(refs)
    parts.append(str(int(limit)))
    return " ".join(parts)


_REF = re.compile(r"^(msgid=\S+|timestamp=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z|\*)$")


def valid_msgref(ref):
    return bool(_REF.match(ref or ""))


# --- typing ---------------------------------------------------------------------------------------------------

class TypingSender:
    """When to tell others we are typing: ``active`` while text is being entered, ``paused`` after a pause with
    text left in the box, ``done`` when the box is emptied or another tab is chosen. Sending a message needs no
    ``done``: it ends the state by itself (``message_sent``).

    The class decides and returns ``(target, state)`` pairs to send, so it can be tested with a fake clock.
    """

    ACTIVE_INTERVAL = 3.0   # The spec asks for no more than one ``active`` every three seconds.
    PAUSE_AFTER = 5.0       # Seconds without a keystroke before ``paused``.

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.target = None
        self.state = ""          # "", "active" or "paused"
        self.sent_at = 0.0
        self.last_edit = 0.0

    @staticmethod
    def counts_as_typing(text):
        """A line that starts with a single ``/`` is a command, which others are not shown as typing."""
        stripped = text.strip()
        return bool(stripped) and not (stripped.startswith("/") and not stripped.startswith("//"))

    def text_changed(self, target, text):
        now = self.clock()
        actions = []
        if self.target is not None and target != self.target and self.state:
            actions.append((self.target, "done"))
            self.state = ""
        if not target:
            self.target = None
            return actions
        self.target = target
        if self.counts_as_typing(text):
            self.last_edit = now
            if self.state != "active" or now - self.sent_at >= self.ACTIVE_INTERVAL:
                actions.append((target, "active"))
                self.state = "active"
                self.sent_at = now
        elif self.state:
            actions.append((target, "done"))
            self.state = ""
        return actions

    def tick(self):
        """Called on a timer: ``paused`` once the typing has stopped for a while."""
        if self.state == "active" and self.target and self.clock() - self.last_edit >= self.PAUSE_AFTER:
            self.state = "paused"
            return [(self.target, "paused")]
        return []

    def message_sent(self):
        self.state = ""


class TypingBoard:
    """Who is typing where, from the ``typing`` tags of others. An ``active`` state ends after 6 seconds without
    news and a ``paused`` one after 30, as the specification says, so a lost ``done`` never leaves a name up."""

    ACTIVE_SECONDS = 6.0
    PAUSED_SECONDS = 30.0

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.entries = {}   # folded target -> {nick: (state, expires)}

    def update(self, target, nick, state):
        """Apply a ``typing`` value. Returns True when the set of names for the target changed."""
        before = self.names(target)
        room = self.entries.setdefault(target, {})
        if state == "active":
            room[nick] = (state, self.clock() + self.ACTIVE_SECONDS)
        elif state == "paused":
            room[nick] = (state, self.clock() + self.PAUSED_SECONDS)
        else:
            room.pop(nick, None)   # "done", or a value we do not know
        return self.names(target) != before

    def clear(self, target, nick):
        """A message from ``nick`` ends their typing."""
        return self.update(target, nick, "done")

    def names(self, target):
        """Nicknames shown as typing in ``target``, in the order they started. Ended entries are dropped."""
        room = self.entries.get(target)
        if not room:
            return []
        now = self.clock()
        for nick in [name for name, (_, expires) in room.items() if expires <= now]:
            del room[nick]
        return list(room)

    def forget_nick(self, nick):
        for room in self.entries.values():
            room.pop(nick, None)

    def clear_all(self):
        self.entries.clear()


def typing_text(nicks):
    """``bob is typing…``, ``bob and amy are typing…``, or ``Several people are typing…`` for more than three."""
    if not nicks:
        return ""
    if len(nicks) == 1:
        return f"{nicks[0]} is typing…"
    if len(nicks) == 2:
        return f"{nicks[0]} and {nicks[1]} are typing…"
    if len(nicks) == 3:
        return f"{nicks[0]}, {nicks[1]} and {nicks[2]} are typing…"
    return "Several people are typing…"
