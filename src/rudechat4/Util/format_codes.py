#!/usr/bin/env python3
"""IRC colour and format codes for the entry box: wrap or insert them, read them back, strip them, and turn
the optional ``*bold*`` shorthand into codes. Nothing here needs Qt, so it can be tested on its own."""
from rudechat4.Util.digits import is_digits
import re

BOLD, ITALIC, UNDERLINE, STRIKE, INVERSE = "\x02", "\x1D", "\x1F", "\x1E", "\x16"
COLOR, RESET = "\x03", "\x0F"
FORMAT_CODES = (BOLD, ITALIC, UNDERLINE, STRIKE, INVERSE)
DEFAULT_COLOR = 99   # "No colour": the chat's own text or background colour.

# The same reading the chat view uses: \x03, up to two digits, and ",digits" only after a foreground.
COLOR_CODE = re.compile(r"\x03(?:(\d{1,2})(?:,(\d{1,2}))?)?")
_ANY_CODE = re.compile(r"\x03(?:\d{1,2}(?:,\d{1,2})?)?|[\x02\x1D\x1F\x1E\x16\x0F]")


def color_number(value):
    """``value`` as a two-digit string, or None when it is not a colour number from 0 to 99."""
    text = str(value).strip()
    if not is_digits(text) or not 0 <= int(text) <= 99:
        return None
    return f"{int(text):02d}"


def color_prefix(foreground=None, background=None):
    """The code that starts a colour. A background alone uses 99 (default) for the foreground."""
    fg, bg = color_number(foreground) if foreground is not None else None, \
        color_number(background) if background is not None else None
    if fg is None and bg is None:
        return COLOR
    if bg is None:
        return f"{COLOR}{fg}"
    return f"{COLOR}{fg or '99'},{bg}"


def _ends_ambiguously(prefix, selection):
    """True when the text after a foreground-only colour would be read as part of it (a comma and a digit)."""
    return bool(re.match(r",\d", selection)) and "," not in prefix


def wrap_with_color(text, start, end, foreground=None, background=None):
    """``text`` with ``start:end`` coloured, and the index just after the coloured part.

    The colour is closed with a bare ``\\x03``. A digit that follows would be read as a new colour, and a selection
    that starts with ",5" would be read as a background, so a pair of bold codes (which cancel) is put in between.
    """
    prefix = color_prefix(foreground, background)
    selection = text[start:end]
    guard = BOLD * 2 if _ends_ambiguously(prefix, selection) else ""
    closing = COLOR + (BOLD * 2 if text[end:end + 1].isdigit() else "")
    wrapped = prefix + guard + selection + closing
    return text[:start] + wrapped + text[end:], start + len(wrapped)


def wrap_with_format(text, start, end, code):
    """``text`` with ``start:end`` wrapped in ``code`` and a reset, and the index after it."""
    wrapped = f"{code}{text[start:end]}{RESET}"
    return text[:start] + wrapped + text[end:], start + len(wrapped)


def insert_code(text, position, code):
    """``text`` with ``code`` inserted at ``position``, and the cursor index after it."""
    return text[:position] + code + text[position:], position + len(code)


def strip_codes(text):
    """``text`` without any colour or format codes."""
    return _ANY_CODE.sub("", text)


def has_codes(text):
    return bool(_ANY_CODE.search(text))


def scan(text):
    """Walk ``text`` and describe it for display: a list of ``(start, end, is_code, state)``.

    ``state`` is a dict with ``bold``, ``italic``, ``underline``, ``strike``, ``inverse``, ``fg`` and ``bg`` (a
    number or None for the default) that applies to the text run. Code runs carry the state before them.
    Indices are Python indices.
    """
    state = {"bold": False, "italic": False, "underline": False, "strike": False,
             "inverse": False, "fg": None, "bg": None}
    out = []
    index, length = 0, len(text)
    plain_from = 0
    while index < length:
        char = text[index]
        if char in FORMAT_CODES or char in (COLOR, RESET):
            if plain_from < index:
                out.append((plain_from, index, False, dict(state)))
            before = dict(state)
            if char == COLOR:
                match = COLOR_CODE.match(text, index)
                stop = match.end()
                if match.group(1) is None:
                    state["fg"] = state["bg"] = None
                else:
                    fg = int(match.group(1))
                    state["fg"] = None if fg == DEFAULT_COLOR else fg
                    if match.group(2) is not None:
                        bg = int(match.group(2))
                        state["bg"] = None if bg == DEFAULT_COLOR else bg
            else:
                stop = index + 1
                if char == BOLD:
                    state["bold"] = not state["bold"]
                elif char == ITALIC:
                    state["italic"] = not state["italic"]
                elif char == UNDERLINE:
                    state["underline"] = not state["underline"]
                elif char == STRIKE:
                    state["strike"] = not state["strike"]
                elif char == INVERSE:
                    state["fg"], state["bg"] = state["bg"], state["fg"]
                    state["inverse"] = not state["inverse"]
                else:  # RESET
                    state = {"bold": False, "italic": False, "underline": False, "strike": False,
                             "inverse": False, "fg": None, "bg": None}
            out.append((index, stop, True, before))
            index = plain_from = stop
            continue
        index += 1
    if plain_from < length:
        out.append((plain_from, length, False, dict(state)))
    return out


# The shorthand. A marker opens after the start of the line, a space or punctuation, and closes before one, with
# no space inside the marks. That leaves snake_case, 2*3*4, file*.txt and web addresses alone.
_SHORTHAND = (
    (re.compile(r"(?<![\w_\\/])__(?![\s_])(.+?)(?<![\s_\\])__(?![\w_/])"), UNDERLINE),
    (re.compile(r"(?<![\w~\\/])~~(?![\s~])(.+?)(?<![\s~\\])~~(?![\w~/])"), STRIKE),
    (re.compile(r"(?<![\w*\\/])\*(?![\s*])([^*]+?)(?<![\s\\])\*(?![\w*/])"), BOLD),
    (re.compile(r"(?<![\w_\\/])_(?![\s_])([^_]+?)(?<![\s\\])_(?![\w_/])"), ITALIC),
)
_ESCAPED = re.compile(r"\\([*_~])")
# A web address, without any marks that close around it, as in *see http://example.com*
_LINK = re.compile(r"(?:\b[a-z][a-z0-9+.-]*://|\bwww\.)\S+?(?=[*_~]*[.,;:!?)]*(?:\s|$))", re.IGNORECASE)
_HELD = re.compile("\x00(\\d+)\x00")


def shorthand_to_codes(line):
    """``*bold*``, ``_italic_``, ``__underline__`` and ``~~strike~~`` as IRC codes. A backslash before a mark
    (``\\*``) keeps it as typed. Web addresses and file paths are left alone. So are commands, except the
    text of ``/me``."""
    if line.startswith("/"):
        if line.lower().startswith("/me "):
            return line[:4] + shorthand_to_codes(line[4:])
        return line
    links = []

    def hold(match):
        links.append(match.group(0))
        return f"\x00{len(links) - 1}\x00"

    line = _LINK.sub(hold, line.replace("\x00", ""))
    for pattern, code in _SHORTHAND:
        line = pattern.sub(lambda m, code=code: f"{code}{m.group(1)}{code}", line)
    return _HELD.sub(lambda m: links[int(m.group(1))], _ESCAPED.sub(r"\1", line))
