#!/usr/bin/env python3
"""Checks for values read from ``gui_config.ini``, so a typo can't break drawing."""
import logging
import re

from PyQt6.QtGui import QColor

FONT_SIZE_RANGE = (4, 96)

# The style words a ``*_font_style`` setting may hold, and other spellings for them.
FONT_STYLES = ("bold", "italic", "underline", "strikeout")
_STYLE_ALIASES = {"strikethrough": "strikeout", "strike": "strikeout", "oblique": "italic", "b": "bold",
                  "i": "italic", "u": "underline", "s": "strikeout"}


def parse_font_style(value):
    """``value`` as ``(styles, unknown words)``: the style words in ``FONT_STYLES`` order, and what wasn't one.

    Words are separated by spaces or commas, in any case. ``strikethrough`` and ``oblique`` are accepted for
    ``strikeout`` and ``italic``.
    """
    found, unknown = set(), []
    for word in re.split(r"[\s,;+]+", str(value or "").casefold()):
        if not word or word in ("normal", "regular", "none"):
            continue
        word = _STYLE_ALIASES.get(word, word)
        if word in FONT_STYLES:
            found.add(word)
        else:
            unknown.append(word)
    return tuple(name for name in FONT_STYLES if name in found), unknown


def checked_font_style(value, key=''):
    """``value`` as a text of style words in a fixed order, such as ``bold italic``. An unknown word is dropped
    with one warning that names the key; nothing is raised."""
    styles, unknown = parse_font_style(value)
    if unknown:
        logging.warning(f"Unknown font style {' '.join(unknown)!r} for '{key}'. Use any of: "
                        f"{', '.join(FONT_STYLES)}. Ignoring it.")
    return " ".join(styles)


def checked_color(value, default, key=''):
    """Return ``value`` if Qt accepts it as a colour, otherwise ``default``.

        Qt turns an unreadable colour such as ``#ff00zz`` into an invalid colour that
        draws as black, with no error. This logs one warning that names the key and
        returns the default instead. The text is returned as written, not rewritten.
    """
    text = str(value).strip()
    if QColor(text).isValid():
        return text
    logging.warning(f"Invalid colour {text!r} for '{key}'. Using {default!r}.")
    return default


def checked_font_size(value, default, key=''):
    """Return ``value`` as an int inside ``FONT_SIZE_RANGE``, otherwise ``default``."""
    low, high = FONT_SIZE_RANGE
    try:
        size = int(str(value).strip())
    except ValueError:
        size = None
    if size is not None and low <= size <= high:
        return size
    logging.warning(f"Invalid font size {value!r} for '{key}'. It must be a whole number from {low} to {high}. Using {default}.")
    return default
