#!/usr/bin/env python3
"""Monospace fonts: load the bundled one, check the one the user chose, and build font lists that end in a monospace font.

Chat art and aligned columns need every character to be the same width, so a proportional font must never be
used for the chat, the lists or the entry box, whatever is installed on the machine. RudeChat ships the Hack
font (``Resources/Fonts``, MIT licence, see ``LICENSE-Hack.md`` there) and loads it at start-up. A font the user
names that is missing, or is not monospace, is replaced by Hack. The style sheets and text formats list Hack and
the generic ``monospace`` after the chosen font, so even a failure to load leaves a monospace face.
"""
import logging
import os
import re

from PyQt6.QtGui import QFont, QFontDatabase, QGuiApplication

BUNDLED_FAMILY = "Hack"
FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Resources", "Fonts")
FALLBACKS = (BUNDLED_FAMILY, "monospace")   # Tried, in this order, after the font the user chose.

_loaded = set()      # Font files already given to Qt.
_warned = set()      # Families already reported, so each is logged once.


def _have_application():
    return QGuiApplication.instance() is not None


def installed_families():
    """The font families Qt can use, bundled ones included."""
    return QFontDatabase.families()


def is_fixed(family):
    """True when Qt says every character of ``family`` has the same width."""
    return QFontDatabase.isFixedPitch(family)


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
    wanted = family.strip().casefold()
    for name in installed_families():
        if name.casefold() == wanted:
            return name
    return None


def monospace_problem(family):
    """Why ``family`` can't be used for chat text, or None when it can."""
    if not family or not family.strip():
        return "No font name was given."
    if not _have_application():
        return None
    spelling = _installed_spelling(family)
    if spelling is None:
        return f"The font '{family}' is not installed on this computer."
    if not is_fixed(spelling):
        return f"The font '{family}' is not a monospace font, so columns and art would not line up."
    return None


def usable_family(family):
    """``family`` as Qt spells it when it is installed and monospace, else the bundled Hack, else the system's
    fixed-width font. The reason for a change is logged once. Without a ``QApplication`` it returns ``family``."""
    requested = (family or "").strip()
    if not _have_application():
        return requested or BUNDLED_FAMILY
    problem = monospace_problem(requested)
    if problem is None:
        return _installed_spelling(requested)
    if requested.casefold() not in _warned:
        _warned.add(requested.casefold())
        if requested:
            logging.warning(f"{problem} Using {BUNDLED_FAMILY} instead.")
    spelling = _installed_spelling(BUNDLED_FAMILY)
    if spelling and is_fixed(spelling):
        return spelling
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family() or "monospace"


def family_list(family):
    """The families to try, in order: ``family``, then the fallbacks, without repeats."""
    result = [family] if family else []
    for name in FALLBACKS:
        if name.casefold() not in (item.casefold() for item in result):
            result.append(name)
    return result


def css_family(family):
    """A ``font-family`` value for a style sheet: the chosen font, Hack, then the generic monospace family.

    Characters that could end the declaration are dropped from the name, so a font name read from a file
    can't add rules of its own.
    """
    safe = re.sub(r'[^\w .+\-]', '', family or "").strip()
    parts = [f'"{name}"' if name != "monospace" else name for name in family_list(safe)]
    return ", ".join(parts)


def mono_font(family, size):
    """A ``QFont`` that is monospace even when ``family`` is missing."""
    font = QFont(family, size)
    font.setFamilies(family_list(family))
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True)
    return font
