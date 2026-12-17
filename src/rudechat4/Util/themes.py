#!/usr/bin/env python3
"""The built-in colour themes, and what keeps text readable when the background changes.

A theme is a set of the colour settings. The settings don't record a theme's name: choosing one fills the colour
fields, and the theme shown is one the fields match. Fonts are not part of a theme.

The user's own themes are one JSON file each in the ``themes`` folder of the config folder, so they can be passed
around: ``{"name": "Mine", "colours": {"window_bg": "#000000", ...}}``. A file from someone else is only trusted as
far as its colours are ones Qt understands.
"""
from PyQt6.QtGui import QColor

from rudechat4.Util.preset_files import CUSTOM, PresetStore

def _theme(window_bg, fg, entry_bg, selection, current_bg, needwho, away, nickname, scrollbar, url, list_bg=None):
    return {
        ("Chat", "window_bg"): window_bg, ("Chat", "window_fg"): fg,
        ("Chat", "chat_bg"): window_bg, ("Chat", "chat_fg"): fg,
        ("Entry", "entry_bg"): entry_bg, ("Entry", "entry_fg"): fg, ("Entry", "entry_selected_bg"): selection,
        ("Lists", "list_bg"): list_bg or window_bg, ("Lists", "list_channel_current_bg"): current_bg,
        ("Lists", "list_channel_needwho_fg"): needwho, ("Lists", "list_server_fg"): fg,
        ("Lists", "list_channel_fg"): fg, ("Lists", "list_user_fg"): fg, ("Lists", "list_user_away_fg"): away,
        ("Utility", "main_nickname_color"): nickname, ("Utility", "scrollbar_bg"): scrollbar,
        ("Utility", "url_color"): url,
    }


# The first one is what gui_config.ini ships with.
THEMES = {
    "RudeChat Dark": _theme("#1b1e20", "#C0FFEE", "#2a2e32", "#C0FFEE", "#2986cc", "#a4a4a4", "#4c6c3b",
                            "#39ff14", "#2a2e32", "#3d85c6"),
    "Light": _theme("#fafafa", "#1f2328", "#eceef1", "#b6d7ff", "#b6d7ff", "#777777", "#8c959f",
                    "#0a7d00", "#c4c8ce", "#0b5fad", list_bg="#f0f1f3"),
    "Solarized Dark": _theme("#002b36", "#93a1a1", "#073642", "#586e75", "#586e75", "#657b83", "#586e75",
                             "#859900", "#073642", "#268bd2"),
    "High Contrast": _theme("#000000", "#ffffff", "#000000", "#0050d0", "#0050d0", "#bbbbbb", "#999999",
                            "#00ff00", "#666666", "#66ccff"),
}


def _colour_text(value):
    """``value`` as ``#rrggbb`` (``#aarrggbb`` when see-through), or None when Qt doesn't know it."""
    colour = QColor(value.strip()) if isinstance(value, str) else QColor()
    if not colour.isValid():
        return None
    return colour.name(QColor.NameFormat.HexArgb) if colour.alpha() < 255 else colour.name()


def _read(colours):
    theme = dict(next(iter(THEMES.values())))  # A colour the file leaves out keeps its default
    found = 0
    for section, option in theme:
        if option in colours:
            colour = _colour_text(colours[option])
            if colour is None:
                raise ValueError(f"{option} is not a colour")
            theme[section, option] = colour
            found += 1
    if not found:
        raise ValueError("it has no colours RudeChat uses")
    return theme


def _write(theme):
    colours = {}
    for (_section, option), value in theme.items():
        colours[option] = _colour_text(value)
        if colours[option] is None:
            raise ValueError(f"'{value}' isn't a colour Qt understands.")
    return colours


THEME_STORE = PresetStore("theme", "themes", "colours", THEMES, _read, _write)


def same(first, second):
    return QColor(first) == QColor(second)


def _luminance(colour):
    parts = (colour.redF(), colour.greenF(), colour.blueF())
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def readable_colour(colour, background):
    """``colour``, darkened if need be to show up on a light ``background``. Unchanged on a dark one.

    Nickname colours are picked to be bright, for a dark background, and the saved colour is left as it is.
    """
    shown, behind = QColor(colour), QColor(background)
    if not shown.isValid() or not behind.isValid() or _luminance(behind) < 0.4:
        return shown
    limit = (_luminance(behind) + 0.05) / 3.5 - 0.05  # A contrast of 3.5 to 1
    while _luminance(shown) > limit:
        shown = shown.darker(110)
    return shown
