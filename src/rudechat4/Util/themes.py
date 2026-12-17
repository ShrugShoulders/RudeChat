#!/usr/bin/env python3
"""The built-in colour themes, and what keeps text readable when the background changes.

A theme is a set of the colour settings. The settings don't record a theme's name: choosing one fills the colour
fields, and the theme shown is one the fields match. Fonts are not part of a theme.

The user's own themes are one JSON file each in the ``themes`` folder of the config folder, so they can be passed
around: ``{"name": "Mine", "colours": {"window_bg": "#000000", ...}}``. A file from someone else is only trusted as
far as its colours are ones Qt understands.
"""
import json
import logging
import os
import re

from PyQt6.QtGui import QColor

from rudechat4.Util import config_store
from rudechat4.Util.atomic_write import make_private_dir, write_text_atomically_sync

CUSTOM = "Custom"
FOLDER = "themes"
MAX_FILE_BYTES = 16 * 1024
_NAME = re.compile(r"[\w ()'+-]{1,40}")
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)")  # Windows won't keep a file under these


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


def themes_folder():
    return os.path.join(config_store.G_CONFIG_DIR, FOLDER)


def name_problem(name):
    """Why a theme can't be called ``name``, or None when it can."""
    if not _NAME.fullmatch(name) or name != name.strip():
        return "Use 1 to 40 letters, digits, spaces or ( ) ' + - _ characters."
    if name.casefold() in (other.casefold() for other in (*THEMES, CUSTOM)):
        return f"'{name}' is the name of a built-in theme."
    return None


def _colour_text(value):
    """``value`` as ``#rrggbb`` (``#aarrggbb`` when see-through), or None when Qt doesn't know it."""
    colour = QColor(value.strip()) if isinstance(value, str) else QColor()
    if not colour.isValid():
        return None
    return colour.name(QColor.NameFormat.HexArgb) if colour.alpha() < 255 else colour.name()


def _read_theme(path):
    """``(name, theme)`` from one file. Raises ``ValueError`` or ``OSError`` when it isn't a usable theme."""
    with open(path, "rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("the file is too large")
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not isinstance(data.get("colours"), dict):
        raise ValueError("it needs a name and colours")
    problem = name_problem(data["name"])
    if problem:
        raise ValueError(problem)
    theme = dict(next(iter(THEMES.values())))  # A colour the file leaves out keeps its default
    found = 0
    for section, option in theme:
        if option in data["colours"]:
            colour = _colour_text(data["colours"][option])
            if colour is None:
                raise ValueError(f"{option} is not a colour")
            theme[section, option] = colour
            found += 1
    if not found:
        raise ValueError("it has no colours RudeChat uses")
    return data["name"], theme


def _user_files():
    """``{name: (path, theme)}`` for the usable files, sorted by name. Others are logged and skipped."""
    folder, found, taken = themes_folder(), {}, set()
    try:
        files = sorted(file for file in os.listdir(folder) if file.lower().endswith(".json"))
    except OSError:
        return {}
    for file in files:
        path = os.path.join(folder, file)
        try:
            name, theme = _read_theme(path)
        except (OSError, ValueError, RecursionError) as e:
            logging.warning(f"Skipping the theme file {path}: {e}")
            continue
        if name.casefold() not in taken:
            taken.add(name.casefold())
            found[name] = (path, theme)
    return {name: found[name] for name in sorted(found, key=str.casefold)}


def user_themes():
    return {name: theme for name, (_path, theme) in _user_files().items()}


def _find(name):
    return next(((other, path) for other, (path, _theme) in _user_files().items()
                 if other.casefold() == name.casefold()), None)


def saved_name(name):
    """The name of the user's theme called ``name``, whatever its capitals, or None."""
    found = _find(name)
    return found[0] if found else None


def save_theme(name, theme):
    """Write the user's theme ``name``, replacing one of that name. Raises ``ValueError`` or ``OSError``."""
    problem = name_problem(name)
    if problem:
        raise ValueError(problem)
    colours = {}
    for (_section, option), value in theme.items():
        colours[option] = _colour_text(value)
        if colours[option] is None:
            raise ValueError(f"'{value}' isn't a colour Qt understands.")
    found = _find(name)
    if found:
        path = found[1]
    else:
        make_private_dir(themes_folder())
        stem = f"{name} theme" if _RESERVED.fullmatch(name) else name
        path, number = os.path.join(themes_folder(), f"{stem}.json"), 1
        while os.path.exists(path):  # A file that holds another theme, or one that couldn't be read
            number += 1
            path = os.path.join(themes_folder(), f"{stem} ({number}).json")
    write_text_atomically_sync(path, json.dumps({"name": name, "colours": colours}, indent=2) + "\n")


def delete_theme(name):
    found = _find(name)
    if found:
        os.remove(found[1])


def matching_theme(values, preferred=None):
    """The name of a theme whose colours ``values`` ({(section, option): colour}) shows, or ``CUSTOM``.

    ``preferred`` wins when it matches, as two themes can hold the same colours.
    """
    everything = {**THEMES, **user_themes()}
    for name in sorted(everything, key=lambda name: name != preferred):
        theme = everything[name]
        if all(QColor(values.get(key, "")) == QColor(colour) for key, colour in theme.items() if key in values):
            return name
    return CUSTOM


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
