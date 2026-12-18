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
    "Solarized Light": _theme("#fdf6e3", "#3f555d", "#eee8d5", "#d8d0b4", "#d8d0b4", "#7b8a8b", "#93a1a1",
                              "#5f7000", "#d6ceb5", "#1a6ea8", list_bg="#f5eedb"),
    "Dracula": _theme("#282a36", "#f8f8f2", "#343746", "#44475a", "#44475a", "#9aa0c0", "#6272a4",
                      "#50fa7b", "#44475a", "#8be9fd", list_bg="#21222c"),
    "Nord": _theme("#2e3440", "#d8dee9", "#3b4252", "#4c566a", "#4c566a", "#8f9bb3", "#616e88",
                   "#a3be8c", "#434c5e", "#88c0d0"),
    "Gruvbox Dark": _theme("#282828", "#ebdbb2", "#3c3836", "#504945", "#504945", "#a89984", "#7c6f64",
                           "#b8bb26", "#504945", "#83a598"),
    "Gruvbox Light": _theme("#fbf1c7", "#3c3836", "#ebdbb2", "#d5c4a1", "#d5c4a1", "#7c6f64", "#928374",
                            "#66620d", "#d5c4a1", "#076678", list_bg="#f2e5bc"),
    "Monokai": _theme("#272822", "#f8f8f2", "#34352f", "#49483e", "#49483e", "#a59f85", "#75715e",
                      "#a6e22e", "#49483e", "#66d9ef"),
    "Tokyo Night": _theme("#1a1b26", "#c0caf5", "#24283b", "#33467c", "#33467c", "#8089b3", "#565f89",
                          "#9ece6a", "#292e42", "#7aa2f7", list_bg="#16161e"),
    "Amber Terminal": _theme("#100b00", "#ffb000", "#1c1400", "#4d3500", "#4d3500", "#b37b00", "#805800",
                             "#ffd75f", "#4d3500", "#ffe0a3"),
    "Green Terminal": _theme("#001100", "#33ff33", "#002200", "#005500", "#005500", "#22aa22", "#187a18",
                             "#b6ffb6", "#004400", "#99ffcc"),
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


def contrast(first, second):
    """The WCAG contrast of two colours, from 1 (the same) to 21 (black on white)."""
    low, high = sorted((_luminance(QColor(first)), _luminance(QColor(second))))
    return (high + 0.05) / (low + 0.05)


def text_on(background, preferred):
    """``preferred`` when text in it reads well on ``background``, else black or white, whichever reads better."""
    if contrast(preferred, background) >= 4.5:
        return preferred
    return max(("#000000", "#ffffff"), key=lambda colour: contrast(colour, background))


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
