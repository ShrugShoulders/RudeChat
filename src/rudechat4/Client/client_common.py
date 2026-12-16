"""Small helpers shared by the client and its mixins."""
import contextvars
import functools
import re

from PyQt6.QtGui import QColor

_HEX_COLOR_RE = re.compile(r'^[0-9a-fA-F]{6}$')


def normalize_note_color(value, default):
    """Return a color as lowercase '#rrggbb', the same form QColor.name() gives.

    The highlight code compares these strings with QColor.name(), so named colors
    ('red') and capitalised hex ('#FF0000') must be converted. Invalid values use the default.
    """
    color = QColor(str(value).strip())
    if not color.isValid():
        color = QColor(default)
    return color.name()


@functools.lru_cache(maxsize=1024)
def _ansi_color_start(hex_color):
    """Return the 24-bit ANSI start sequence for a hex colour, or None if it isn't six hex digits."""
    hex_color = str(hex_color).lstrip('#')
    if not _HEX_COLOR_RE.match(hex_color):
        return None
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return f"\x1b[38;2;{r};{g};{b}m"


@functools.lru_cache(maxsize=256)
def _mention_regex(nicks):
    """One regex that matches any of ``nicks`` (lowercase, longest first) as a whole word."""
    alternation = "|".join(re.escape(n) for n in nicks)
    return re.compile(r'(?<![./])\b(?:' + alternation + r')\b(?![./])', re.IGNORECASE)


# Set while a command typed in a pop-out window runs: (channel, window). The command then acts on
# that channel and writes its output to that window, not to the channel selected in the main window.
# Each asyncio task copies the context when it is created, so two windows never see each other's value.
_pop_out_context = contextvars.ContextVar("pop_out_context", default=None)


class UploadError(Exception):
    """An upload failed. The message is shown to the user."""
