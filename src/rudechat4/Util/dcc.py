#!/usr/bin/env python3
"""DCC without sockets: reading offers, checking what they ask for, and the settings.

DCC is arranged over CTCP and then carried by a direct TCP connection. An offer comes from
another user, so everything in it is untrusted: the file name can try to leave the download
folder, the address can point at your own network, and the size can be anything. The functions
here decide what is acceptable. ``Client/rude_dcc.py`` does the connecting and copying.

The offers are the text of a CTCP message after ``DCC``::

    SEND <filename> <ip> <port> [<size>] [<token>]     a file. Port 0 and a token mean "passive".
    CHAT chat <ip> <port> [<token>]                    a private chat. Port 0 and a token mean "passive".
    RESUME <filename> <port> <position> [<token>]      ask to continue a file from a byte
    ACCEPT <filename> <port> <position> [<token>]      the answer to RESUME

``<ip>`` is an IPv4 address written as one decimal number, or an IPv6 address as text.
"""
from rudechat4.Util.digits import is_digits
import configparser
from dataclasses import dataclass, field
import errno
import ipaddress
import logging
import os
import re
import secrets

log = logging.getLogger("rudechat4.dcc")  # Written to RudeChat4.log with the rest of the DCC lines.

# Offers we can act on. SSEND and SCHAT (the same over TLS) are not supported.
KINDS = ("SEND", "CHAT", "RESUME", "ACCEPT")

MIN_PORT = 1024
MAX_FILENAME_BYTES = 200
MAX_OFFER_CHARS = 450  # A CTCP message is one IRC line, so an offer can't be longer than this.

# Names Windows will not use as a file name, with or without an extension.
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_UNSAFE_QUOTE = re.compile(r'["\x00-\x1f\x7f]')  # Characters that would break an offer apart
_UNSAFE_CHARS = re.compile(r'[\x00-\x1f\x7f\\/:*?"<>|]')


class DccError(ValueError):
    """An offer that can't be read or can't be accepted. The message says why, in words for the user."""


@dataclass
class Offer:
    """What a DCC message asked for."""
    kind: str                  # SEND, CHAT, RESUME or ACCEPT
    filename: str = ""         # As the sender wrote it. Pass it through safe_filename before using it.
    host: str = ""             # An IP address as text. Empty for RESUME and ACCEPT.
    port: int = 0
    size: int = 0              # SEND: the file size, 0 if the sender didn't say.
    position: int = 0          # RESUME and ACCEPT: the byte to continue from.
    token: str = ""            # Names a passive offer, and its answer.

    @property
    def passive(self):
        """A passive offer has no address yet: the receiver is asked to listen and say where."""
        return self.kind in ("SEND", "CHAT") and self.port == 0 and bool(self.token)


def split_arguments(text):
    """Split on spaces, keeping a "double quoted" part, which may hold spaces, as one word."""
    words, current, quoted, started = [], [], False, False
    for char in text:
        if char == '"':
            quoted = not quoted
            started = True
        elif char == " " and not quoted:
            if started:
                words.append("".join(current))
                current, started = [], False
        else:
            current.append(char)
            started = True
    if started:
        words.append("".join(current))
    return words


def quote_filename(name):
    """A file name as it goes into an offer: quoted when it has a space, never with a quote inside."""
    name = _UNSAFE_QUOTE.sub("_", name)
    return f'"{name}"' if " " in name else name


def int_to_ip(value):
    """The address in an offer, an IPv4 number or IPv6 text, as text. Raises DccError for anything else."""
    text = value.strip()
    if is_digits(text):
        number = int(text)
        if number > 0xFFFFFFFF:
            raise DccError(f"The address {text} is not a valid IPv4 number.")
        return str(ipaddress.IPv4Address(number))
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        raise DccError(f"The address {text!r} is not valid.") from None


def ip_to_int(host):
    """An IPv4 address as the number DCC uses. An IPv6 address is returned as text."""
    address = ipaddress.ip_address(host)
    return str(int(address)) if address.version == 4 else str(address)


def _number(text, what, maximum):
    if not is_digits(text):
        raise DccError(f"The {what} {text!r} is not a number.")
    number = int(text)
    if number > maximum:
        raise DccError(f"The {what} {text} is too large.")
    return number


def parse_offer(text):
    """Read the text after ``DCC`` in a CTCP message. Raises DccError when it isn't an offer we can act on."""
    if len(text) > MAX_OFFER_CHARS:
        raise DccError("The offer is too long.")
    words = split_arguments(text.strip())
    if not words:
        raise DccError("An empty DCC message.")
    kind, args = words[0].upper(), words[1:]
    if kind in ("SSEND", "SCHAT"):
        raise DccError(f"Secure DCC ({kind}) is not supported.")
    if kind not in KINDS:
        raise DccError(f"Unknown DCC type {words[0][:20]!r}.")

    if kind == "SEND":
        if len(args) < 3:
            raise DccError("A DCC SEND needs a file name, an address and a port.")
        filename, ip, port = args[0], args[1], _number(args[2], "port", 65535)
        size = _number(args[3], "size", 2**63) if len(args) > 3 else 0
        token = args[4] if len(args) > 4 else ""
        host = int_to_ip(ip) if port or not token else ""  # A passive offer's address is not used.
        return Offer("SEND", filename=filename, host=host, port=port, size=size, token=token[:64])

    if kind == "CHAT":
        if len(args) < 3:
            raise DccError("A DCC CHAT needs a type, an address and a port.")
        port = _number(args[2], "port", 65535)
        token = args[3] if len(args) > 3 else ""
        host = int_to_ip(args[1]) if port or not token else ""
        return Offer("CHAT", host=host, port=port, token=token[:64])

    # RESUME and ACCEPT
    if len(args) < 3:
        raise DccError(f"A DCC {kind} needs a file name, a port and a position.")
    return Offer(kind, filename=args[0], port=_number(args[1], "port", 65535),
                 position=_number(args[2], "position", 2**63), token=(args[3] if len(args) > 3 else "")[:64])


def safe_filename(name):
    """A name that is safe to create in the download folder, whatever the sender wrote.

    Everything before the last ``/`` or ``\\`` is dropped, so ``../../x`` is ``x``. Control characters and
    the characters Windows forbids become ``_``, leading dots and spaces are removed so the file isn't
    hidden, and a name Windows reserves gets a ``_`` in front. The result is never empty.
    """
    name = re.split(r"[\\/]", name)[-1]
    name = _UNSAFE_CHARS.sub("_", name).strip().lstrip(".").rstrip(". ")
    if not name:
        return "file"
    stem, dot, extension = name.partition(".")
    if stem.upper() in _WINDOWS_RESERVED:
        name = "_" + name
    # Cut by bytes, keeping the extension, so the file system accepts the name.
    encoded = name.encode("utf-8")
    if len(encoded) > MAX_FILENAME_BYTES:
        stem, dot, extension = name.rpartition(".")
        if not dot or len(extension.encode("utf-8")) > 20:
            stem, extension = name, ""
        else:
            extension = "." + extension
        room = MAX_FILENAME_BYTES - len(extension.encode("utf-8"))
        name = stem.encode("utf-8")[:room].decode("utf-8", errors="ignore") + extension
    return name


def address_problem(host, port, allow_private=False):
    """Why we must not connect to this address and port, or None when it is fine.

    The offer chooses where we connect, so a hostile one could aim at services on this machine or
    on the local network. Loopback, link-local, multicast and unspecified addresses are always refused.
    Private ranges (192.168.x.x and so on) are refused unless ``allow_private``, for a transfer inside one network.
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return f"{host!r} is not an IP address."
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address.is_loopback:
        return "The address is this machine."
    if address.is_unspecified or address.is_multicast or address.is_link_local or address.is_reserved:
        return "The address is not one a user can be reached on."
    # not is_global also catches 100.64.0.0/10, the shared space that carrier NAT and Tailscale use.
    if not allow_private and (address.is_private or not address.is_global or getattr(address, "is_site_local", False)):
        return "The address is on a private network. Turn on allow_private in the DCC settings to use it."
    if not MIN_PORT <= port <= 65535:
        return f"The port {port} is not allowed. Ports below {MIN_PORT} are refused."
    return None


_PASSIVE_HINT = "Ask them to send it with passive (reverse) DCC, or to open the port in their firewall or router."


def connect_failure(error, nick, host, port):
    """A sentence for why connecting to a DCC offer failed, with what the user can try.

    ``error`` is the OSError from the connection, or a TimeoutError for our own wait running out. The
    error's own text, such as "Connect call failed ('2603:...', 1026, 0, 0)", says where but not why.
    """
    where = f"{host} port {port}" + (" (IPv6)" if ":" in host else "")
    code = getattr(error, "errno", None)

    def codes(*names):  # Names that don't exist on this system (the WSA ones off Windows) are left out
        return {getattr(errno, name) for name in names if hasattr(errno, name)}

    if (isinstance(error, TimeoutError) and code is None) or code in codes("ETIMEDOUT", "WSAETIMEDOUT"):
        return (f"{nick} did not answer at {where}. A firewall or router is probably blocking connections to them. "
                + _PASSIVE_HINT)
    if code in codes("ECONNREFUSED", "WSAECONNREFUSED"):
        return (f"{where} refused the connection: nothing is listening there. {nick} may have cancelled the offer, "
                f"or their client or firewall rejected us. " + _PASSIVE_HINT)
    if code in codes("ENETUNREACH", "EHOSTUNREACH", "WSAENETUNREACH", "WSAEHOSTUNREACH"):
        family = "IPv6" if ":" in host else "IPv4"
        return (f"This computer has no route to {where}. It may not have {family} connectivity. "
                f"Ask {nick} to offer over the other kind of address, or use passive DCC.")
    detail = getattr(error, "strerror", None) or str(error) or type(error).__name__
    return f"Could not connect to {nick} at {where}: {detail}. " + _PASSIVE_HINT


def new_token():
    """A token for a passive offer, hard to guess so a stranger can't answer for the receiver."""
    return secrets.token_hex(6)


def format_wait(seconds):
    """A wait in words: '45 seconds', '2 minutes'."""
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds} seconds"
    return f"{round(seconds / 60)} minutes"


def format_size(count):
    """A byte count for people: ``1.5 MB``."""
    size = float(count)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{count} B"


@dataclass
class DccSettings:
    """The ``[DCC]`` section of gui_config.ini, with every value checked."""
    enabled: bool = True
    download_folder: str = ""
    max_file_mb: int = 0       # 0 means no limit
    allow_private: bool = False
    auto_resume: bool = True
    max_transfers: int = 0     # 0 means no limit
    offer_limits: bool = False  # Flood limits on offers waiting for an answer
    external_ip: str = ""
    port_min: int = 0          # 0 and 0 means any port the system gives
    port_max: int = 0
    offer_timeout: int = 300   # Seconds an offer waits for an answer, either way.
    warnings: list = field(default_factory=list, repr=False)

    SECTION = "DCC"

    @property
    def max_bytes(self):
        return self.max_file_mb * 1024 * 1024   # 0 when there is no limit

    def folder(self):
        """Where downloads go. An empty setting means a RudeChat folder inside Downloads."""
        if self.download_folder:
            return os.path.expanduser(self.download_folder)
        return os.path.join(os.path.expanduser("~"), "Downloads", "RudeChat")

    @classmethod
    def from_config(cls, config):
        """Read the section from a parsed config. A bad value is logged and the default kept."""
        settings = cls()
        if not config.has_section(cls.SECTION):
            return settings

        def read(option, convert, default, accept=lambda value: True):
            raw = config.get(cls.SECTION, option, fallback=None)
            if raw is None or not raw.strip():
                return default
            try:
                value = convert(raw.strip())
                if not accept(value):
                    raise ValueError("out of range")
                return value
            except ValueError:
                log.warning(f"Invalid DCC setting {option} = {raw!r}. Using {default!r}.")
                return default

        def boolean(text):
            try:
                return configparser.ConfigParser.BOOLEAN_STATES[text.lower()]
            except KeyError:
                raise ValueError(text) from None

        settings.enabled = read("dcc_enabled", boolean, True)
        settings.download_folder = read("dcc_download_folder", str, "")
        settings.max_file_mb = read("dcc_max_file_mb", int, 0, lambda value: 0 <= value <= 1_000_000)
        settings.allow_private = read("dcc_allow_private", boolean, False)
        settings.auto_resume = read("dcc_auto_resume", boolean, True)
        settings.max_transfers = read("dcc_max_transfers", int, 0, lambda value: 0 <= value <= 1000)
        settings.offer_limits = read("dcc_offer_limits", boolean, False)
        settings.offer_timeout = read("dcc_offer_timeout", int, 300, lambda value: 10 <= value <= 3600)

        address = read("dcc_external_ip", str, "")
        if address:
            try:
                settings.external_ip = str(ipaddress.ip_address(address))
            except ValueError:
                log.warning(f"Invalid DCC setting dcc_external_ip = {address!r}. Using the connection's address.")
        ports = read("dcc_port_range", str, "")
        if ports:
            match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", ports)
            if match and MIN_PORT <= int(match.group(1)) <= int(match.group(2)) <= 65535:
                settings.port_min, settings.port_max = int(match.group(1)), int(match.group(2))
            else:
                log.warning(f"Invalid DCC setting dcc_port_range = {ports!r}. Use two ports such as 50000-50100.")
        return settings
