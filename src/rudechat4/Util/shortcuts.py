"""Keyboard shortcuts you can change in ``gui_config.ini``.

Each action has a key in the ``[Shortcuts]`` section. A missing key means the
default. A key that is present and blank turns the action off. A key Qt can't
read, one with no Ctrl or Alt that would block typing, or one already used by
another action is logged and the action goes back to its default, or off if the
default is taken too.
"""

import logging
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence

SECTION = 'Shortcuts'

_UNDERLINE_DEFAULT = 'Ctrl+U' if sys.platform == 'darwin' or sys.platform.startswith('win') else 'Ctrl+N'

# (option, label shown in the editor, default). The order is the order in the editor and the
# order that decides which action keeps a key two of them claim.
ACTIONS = (
    ('next_channel', 'Next Channel', 'Ctrl+]'),
    ('next_channel_alt', 'Next Channel (Second Key)', 'PgDown'),
    ('previous_channel', 'Previous Channel', 'Ctrl+['),
    ('previous_channel_alt', 'Previous Channel (Second Key)', 'PgUp'),
    ('next_server', 'Next Server', 'Ctrl+Shift+\\'),
    ('open_gui_config', 'Open GUI Settings', 'Ctrl+W'),
    ('open_server_config', 'Open Server Settings', 'Ctrl+E'),
    ('format_bold', 'Bold', 'Ctrl+B'),
    ('format_italic', 'Italic', 'Ctrl+I'),
    ('format_underline', 'Underline', _UNDERLINE_DEFAULT),
    ('format_strike', 'Strike-Through', 'Ctrl+S'),
    ('format_inverse', 'Inverse', 'Ctrl+/'),
    ('format_color', 'Pick a Colour', 'Ctrl+K'),
    ('format_last_color', 'Use the Last Colour Again', 'Ctrl+Shift+K'),
    ('toggle_format_bar', 'Show or Hide the Formatting Buttons', 'Ctrl+Shift+F'),
    ('toggle_side_pane', 'Show or Hide the User and Channel Lists', 'Ctrl+Shift+L'),
)

LABELS = {option: label for option, label, _ in ACTIONS}
DEFAULTS = {option: default for option, _, default in ACTIONS}

# Keys that stay usable on their own because typing doesn't use them.
_ALLOWED_BARE = {Qt.Key.Key_PageUp, Qt.Key.Key_PageDown}

# Editing keys the entry box needs. Binding one would stop copy, paste or undo from working.
RESERVED = frozenset({
    'Ctrl+C', 'Ctrl+V', 'Ctrl+X', 'Ctrl+Z', 'Ctrl+Y', 'Ctrl+A', 'Ctrl+Shift+Z',
})


def default_shortcuts():
    """Return ``{option: key text}`` for every action, with the defaults."""
    return dict(DEFAULTS)


def normalise(text):
    """Return the portable text of a key sequence, or '' when Qt can't read it."""
    return QKeySequence(text or '', QKeySequence.SequenceFormat.PortableText).toString(
        QKeySequence.SequenceFormat.PortableText)


def problem_with(text):
    """Return why a key text can't be used, or None when it's fine. Blank means off and is fine."""
    text = (text or '').strip()
    if not text:
        return None
    sequence = QKeySequence(text, QKeySequence.SequenceFormat.PortableText)
    if sequence.isEmpty() or not normalise(text):
        return "isn't a key combination Qt understands."
    if normalise(text) in RESERVED:
        return "is needed for copy, paste and undo in the entry box."
    first = sequence[0]
    key = first.key()
    modifiers = first.keyboardModifiers()
    is_function_key = Qt.Key.Key_F1.value <= key.value <= Qt.Key.Key_F35.value
    has_command = bool(modifiers & (Qt.KeyboardModifier.ControlModifier
                                    | Qt.KeyboardModifier.AltModifier
                                    | Qt.KeyboardModifier.MetaModifier))
    if not (has_command or is_function_key or key in _ALLOWED_BARE):
        return "needs Ctrl or Alt held down, or it would stop you typing that key."
    return None


def conflicts(values):
    """Return ``[(option, other_option, key)]`` for every key that two actions share."""
    seen = {}
    found = []
    for option, _, _ in ACTIONS:
        key = normalise(values.get(option, ''))
        if not key:
            continue
        if key in seen:
            found.append((option, seen[key], key))
        else:
            seen[key] = option
    return found


def read_shortcuts(config):
    """Read the ``[Shortcuts]`` section of a parsed gui_config.ini into ``{option: key text}``."""
    values = {}
    for option, _, default in ACTIONS:
        raw = config.get(SECTION, option, fallback=None) if config.has_section(SECTION) else None
        if raw is None:
            values[option] = default
            continue
        raw = raw.strip()
        problem = problem_with(raw)
        if problem:
            logging.warning(f"Shortcut '{option}' = {raw!r} {problem} Using {default!r}.")
            raw = default
        values[option] = normalise(raw)

    # Resolve a key claimed twice: the later action goes back to its default, or off if that is taken too.
    taken = {}
    for option, _, default in ACTIONS:
        key = values[option]
        if key and key in taken:
            logging.warning(f"Shortcut '{option}' uses {key!r}, which '{taken[key]}' already has.")
            key = normalise(default)
            if key in taken or key == values[option]:
                key = ''
            values[option] = key
        if key:
            taken[key] = option
    return values


def problems_in(values):
    """Return a list of messages for a set of ``{option: key text}``. Empty when all are usable."""
    messages = []
    for option, _, _ in ACTIONS:
        problem = problem_with(values.get(option, ''))
        if problem:
            messages.append(f"'{LABELS[option]}' {problem}")
    for option, other, key in conflicts(values):
        messages.append(f"'{LABELS[option]}' and '{LABELS[other]}' both use {key}.")
    return messages


# The /help line for each group of actions. Actions in one group share a line, so a command with two keys lists both.
_HELP = (
    (('next_channel', 'next_channel_alt'), 'Cycles to the next channel'),
    (('previous_channel', 'previous_channel_alt'), 'Cycles to the previous channel'),
    (('next_server',), 'Cycles server selection'),
    (('format_italic',), 'Inserts italic formatting into the selected text'),
    (('format_bold',), 'Inserts bold formatting into the selected text'),
    (('format_underline',), 'Inserts underline formatting into the selected text'),
    (('format_strike',), 'Inserts strike-through formatting into the selected text'),
    (('format_inverse',), 'Inserts inverse formatting into the selected text'),
    (('format_color',), 'Opens the colour picker'),
    (('format_last_color',), 'Applies the last colour used again'),
    (('toggle_format_bar',), 'Shows or hides the formatting buttons'),
    (('toggle_side_pane',), 'Shows or hides the user and channel lists'),
    (('open_gui_config',), 'Opens the GUI config'),
    (('open_server_config',), 'Opens the server config'),
)


def help_lines(values=None):
    """Return the /help lines for the keys in use. ``values`` is ``{option: key text}``, or None for the defaults.

    An action that is turned off is left out. The lines follow the settings, so they change as soon as
    the user applies new shortcuts.
    """
    values = {**DEFAULTS, **(values or {})}
    lines = []
    for options, description in _HELP:
        keys = [values[option] for option in options if values.get(option)]
        if keys:
            lines.append(f"{', '.join(keys)} - {description}")
    if not lines:
        lines.append("No keyboard shortcuts are set.")
    lines.append("Change these in the GUI config under Shortcuts.")
    return lines
