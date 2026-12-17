#!/usr/bin/env python3
"""Fonts: load the bundled one, check the one the user chose, and build font lists that end in a monospace font.

The user may choose any installed font. Chat art and aligned columns only line up in a monospace one, which is why
the default is the Hack font RudeChat ships (``Resources/Fonts``, MIT licence, see ``LICENSE-Hack.md`` there),
loaded at start-up. A font the user names that is not installed is replaced by Hack. The style sheets and text
formats list Hack and a real monospace font the system has after the chosen font, so a font that fails to load
still leaves a monospace face. The generic name ``monospace`` is used only when none is found: it is not an
installed family, and asking Qt for it makes it search every font alias at start-up (the "Populating font family
aliases" warning).
"""
import logging
import os
import re

from PyQt6.QtGui import QFont, QFontDatabase, QGuiApplication

BUNDLED_FAMILY = "Hack"
FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Resources", "Fonts")
GENERIC = "monospace"
# Monospace fonts that come with the systems, best first. One of them follows Hack in the font lists.
SYSTEM_MONOSPACE = ("Menlo", "Monaco", "Consolas", "Courier New", "DejaVu Sans Mono", "Liberation Mono",
                    "Noto Sans Mono", "Courier")
# Colour emoji fonts, best first: macOS, Windows, Linux (Noto is the usual one), then others some systems have.
EMOJI_FAMILIES = ("Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", "Twemoji Mozilla", "EmojiOne Color",
                  "JoyPixels", "Symbola")

_loaded = set()      # Font files already given to Qt.
_warned = set()      # Families already reported, so each is logged once.
_proportional = {}   # {family: is_proportional(family)}
_UNSET = object()
_emoji = _UNSET      # The emoji family found on this system (or None), looked up once
_system_mono = _UNSET  # Likewise for the system monospace font


def _have_application():
    return QGuiApplication.instance() is not None


_FOUNDRY = re.compile(r"\s*\[[^\[\]]*\]\s*$")


def plain_family(name):
    """``name`` without the maker Qt adds in brackets, as in ``Hack [SRC]``.

    Windows and Linux list a family that way, and not under its plain name, when copies from two makers are
    present, such as the bundled Hack beside one the user installed.
    """
    return _FOUNDRY.sub("", name).strip()


def _installed_names():
    """``{name in one case: plain name as Qt spells it}`` for every installed family."""
    return {plain_family(name).casefold(): plain_family(name) for name in installed_families()}


def installed_families():
    """The font families Qt can use, bundled ones included."""
    return QFontDatabase.families()


def is_fixed(family):
    """True when Qt says every character of ``family`` has the same width, in any maker's copy of it."""
    wanted = plain_family(family).casefold()
    return QFontDatabase.isFixedPitch(family) or any(
        QFontDatabase.isFixedPitch(name) for name in installed_families() if plain_family(name).casefold() == wanted)


def font_choices():
    """The installed families as ``(monospace, others)``, each sorted by name and listed once."""
    groups = {}
    for name in installed_families():
        if not QFontDatabase.isPrivateFamily(name):  # The system's own interface fonts
            groups.setdefault(plain_family(name), []).append(name)
    monospace, others = [], []
    for family in sorted(groups, key=str.casefold):
        fixed = any(QFontDatabase.isFixedPitch(name) for name in groups[family])
        (monospace if fixed else others).append(family)
    return monospace, others


def load_bundled_fonts(directory=None):
    """Give the bundled font files to Qt. Returns the families they added, or an empty list when none loaded.

    Call it once after the ``QApplication`` exists and before any window is built. It is safe to call again.
    """
    directory = directory or FONT_DIR
    families = []
    if not _have_application():
        return families
    try:
        names = sorted(name for name in os.listdir(directory) if name.lower().endswith((".ttf", ".otf")))
    except OSError as e:
        logging.warning(f"Could not read the bundled fonts in {directory}: {e}")
        return families
    for name in names:
        path = os.path.join(directory, name)
        if path in _loaded:
            continue
        identifier = QFontDatabase.addApplicationFont(path)
        if identifier < 0:
            logging.warning(f"Qt could not load the bundled font {path}")
            continue
        _loaded.add(path)
        for family in QFontDatabase.applicationFontFamilies(identifier):
            if family not in families:
                families.append(family)
    return families


def _installed_spelling(family):
    """The spelling Qt uses for ``family``, whatever capitals were typed, or None when it is not installed."""
    return _installed_names().get(plain_family(family).casefold())


def font_problem(family):
    """Why ``family`` can't be used, or None when it can."""
    if not family or not family.strip():
        return "No font name was given."
    if not _have_application():
        return None
    if _installed_spelling(family) is None:
        return f"The font '{family}' is not installed on this computer."
    return None


def usable_family(family):
    """``family`` as Qt spells it when it is installed, else the bundled Hack, else the system's fixed-width font.
    The reason for a change is logged once. Without a ``QApplication`` it returns ``family``."""
    requested = (family or "").strip()
    if not _have_application():
        return requested or BUNDLED_FAMILY
    _proportional.clear()  # Settings are being read, so look again
    problem = font_problem(requested)
    if problem is None:
        return _installed_spelling(requested)
    if requested.casefold() not in _warned:
        _warned.add(requested.casefold())
        if requested:
            logging.warning(f"{problem} Using {BUNDLED_FAMILY} instead.")
    return _installed_spelling(BUNDLED_FAMILY) or system_monospace()


def is_proportional(family):
    """True when ``family`` is installed and not monospace. Remembered, as it is asked for every line of chat."""
    if not family or not _have_application():
        return False
    if family not in _proportional:
        _proportional[family] = _installed_spelling(family) is not None and not is_fixed(family)
    return _proportional[family]


def emoji_family(refresh=False):
    """The emoji font installed on this system, as Qt spells it, or None when there is none.

    Without a ``QApplication`` it is None and is not remembered. When no emoji font is found, one warning goes to
    the log, because emoji would then show as empty boxes.
    """
    global _emoji
    if not _have_application():
        return None
    if _emoji is _UNSET or refresh:
        installed = _installed_names()
        _emoji = next((installed[name.casefold()] for name in EMOJI_FAMILIES if name.casefold() in installed), None)
        if _emoji is None:
            logging.warning("No emoji font was found (looked for " + ", ".join(EMOJI_FAMILIES) + "). Emoji may "
                            "show as empty boxes. On Linux, install Noto Color Emoji (fonts-noto-color-emoji).")
    return _emoji


def system_monospace(refresh=False):
    """An installed, fixed-width system font, as Qt spells it, or the generic ``monospace`` when none is found."""
    global _system_mono
    if not _have_application():
        return GENERIC
    if _system_mono is _UNSET or refresh:
        installed = _installed_names()
        found = (installed[n.casefold()] for n in SYSTEM_MONOSPACE if n.casefold() in installed)
        _system_mono = next((n for n in found if is_fixed(n)), GENERIC)
    return _system_mono


def fallbacks():
    """The families tried after the font the user chose: Hack, then a system monospace font."""
    return (BUNDLED_FAMILY, system_monospace())


def family_list(family):
    """The families to try, in order: ``family``, then the fallbacks, then the emoji font, without repeats.

    The emoji font comes last. Qt tries the list for each character, so letters come from the monospace fonts and
    only characters they lack come from the emoji font.
    """
    result = [family] if family else []
    for name in (*fallbacks(), emoji_family()):
        if not name:
            continue
        if name.casefold() not in (item.casefold() for item in result):
            result.append(name)
    return result


def css_family(family):
    """A ``font-family`` value for a style sheet: the chosen font, Hack, a system monospace font, then the emoji font.

    Characters that could end the declaration are dropped from the name, so a font name read from a file
    can't add rules of its own.
    """
    safe = re.sub(r'[^\w .+\-]', '', family or "").strip()
    parts = [f'"{name}"' if name != GENERIC else name for name in family_list(safe)]
    return ", ".join(parts)


def mono_font(family, size):
    """A ``QFont`` for ``family``, which stays monospace when ``family`` is missing."""
    font = QFont(family, size)
    font.setFamilies(family_list(family))
    if not is_proportional(family):  # The hints could make Qt pass over a proportional font the user chose
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setFixedPitch(True)
    return font
