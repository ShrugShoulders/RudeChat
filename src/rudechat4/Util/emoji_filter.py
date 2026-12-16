#!/usr/bin/env python3
"""Text smileys and ``:alias:`` names to emoji, and suggestions for the alias being typed. No Qt.

A smiley is replaced only when it stands alone as a word (``hello :)``, ``ok :D.``), never inside a longer word,
a web address or a ``code span``. Short forms that are also ordinary text, such as ``8)`` (step 8), ``B)`` (option
B), ``3:`` (a time), ``D:`` (a drive) and ``DX``, are not replaced.
"""
import logging
import re

import emoji

# Text smiley -> emoji. A word must equal a key exactly, apart from trailing . , ? ! marks.
SMILEYS = {
    ">:D": "😈", ">:)": "😈", ">:(": "😠", ">:-(": "😠", ">:3": "😼",
    ":)": "🙂", ":-)": "🙂", "=)": "🙂", ":D": "😃", ":-D": "😃", "=D": "😃",
    ":))": "😃", ":-))": "😃", ":)))": "😃", ":-)))": "😃", ":))))": "😃",
    ":(": "☹️", ":-(": "☹️", "=(": "☹️", ":((": "☹️", ":-((": "☹️", ":'(": "😢",
    ";)": "😉", ";-)": "😉",
    ":p": "😋", ";p": "😜", ":P": "😛", ":-P": "😛", ";P": "😜", ";-P": "😜",
    ":O": "😮", ":-O": "😮", ":o": "😮", ":-o": "😮",
    ":|": "😐", ":-|": "😐", ":/": "😕", ":-/": "😕", ":*": "😘", ":-*": "😘",
    "<3": "❤️", "</3": "💔",
    ":@": "😡", ":-@": "😡", "xD": "😆", "XD": "😆",
    ":$": "😳", ":-$": "😳", "O:)": "😇", "O:-)": "😇",
    "8-)": "😎", "B-)": "😎",
    ":S": "😖", ":-S": "😖", ":X": "🤐", ":-X": "🤐",
    ":3": "😺", ";3": "😸", "=^_^=": "😸", ":*3": "😻", "3:<": "😾",
    "(=｀ェ´=)": "😾", "(=；ω；=)": "😿",
    ":^)": "😏", ":'D": "😂", "D':": "😓",
}

# Marks that may follow a smiley, as in "ok :)." or "really :(?".
_TRAILING = ".,?!"
# Parts that are never changed: a `code span` and a web address.
_PROTECTED = re.compile(r"`[^`\n]*`|\b\w+://\S+|\bwww\.\S+", re.IGNORECASE)
# Words are split on spaces and on the IRC format codes, so a bold smiley still counts.
_WORD_BREAK = re.compile(r"(\s+|[\x02\x1D\x1F\x1E\x16\x0F])")


def _smiley(word):
    """The emoji for ``word`` if it is a smiley on its own, with the trailing marks put back, else None."""
    core = word.rstrip(_TRAILING)
    suffix = word[len(core):]
    found = SMILEYS.get(core)
    return None if found is None else found + suffix


def replace_smileys(text):
    """``text`` with every stand-alone smiley replaced by its emoji."""
    parts = _WORD_BREAK.split(text)
    for index in range(0, len(parts), 2):   # The odd entries are the separators.
        replaced = _smiley(parts[index])
        if replaced is not None:
            parts[index] = replaced
    return "".join(parts)


def replace_aliases(text):
    """``text`` with ``:name:`` aliases replaced by their emoji. Unknown names are left as typed."""
    return emoji.emojize(text, language="alias")


def convert(text, smileys=True, aliases=True):
    """Apply the replacements to the parts of ``text`` outside code spans and web addresses.

    It never raises. If a step fails it is logged and the text is returned as it was.
    """
    if not text or not (smileys or aliases):
        return text
    try:
        out, last = [], 0
        for match in _PROTECTED.finditer(text):
            out.append(_convert_plain(text[last:match.start()], smileys, aliases))
            out.append(match.group(0))
            last = match.end()
        out.append(_convert_plain(text[last:], smileys, aliases))
        return "".join(out)
    except Exception as e:
        logging.error(f"Emoji replacement failed: {e}")
        return text


def _convert_plain(text, smileys, aliases):
    if smileys:
        text = replace_smileys(text)
    if aliases:
        text = replace_aliases(text)
    return text


# Suggestions for ":smi" while typing.

_names = None   # (name without colons, emoji) for every alias and English name, built when first needed


def alias_table():
    """Every ``(name, emoji)`` pair the emoji library knows, sorted by name. Built once."""
    global _names
    if _names is None:
        seen = {}
        for char, data in emoji.EMOJI_DATA.items():
            for name in [data.get("en"), *data.get("alias", [])]:
                if name and name.startswith(":") and name.endswith(":"):
                    seen.setdefault(name[1:-1], char)
        _names = sorted(seen.items())
    return _names


def suggest(prefix, limit=8):
    """Up to ``limit`` ``(name, emoji)`` pairs for what has been typed after a colon.

    Names that start with ``prefix`` come first, shortest first, then names that contain it. Skin-tone variants
    are left out unless the prefix asks for one.
    """
    prefix = prefix.lower().strip(":")
    if len(prefix) < 2:
        return []
    wants_tone = "skin" in prefix or "tone" in prefix
    starts, inside = [], []
    for name, char in alias_table():
        if not wants_tone and "skin_tone" in name:
            continue
        lowered = name.lower()
        if lowered.startswith(prefix):
            starts.append((name, char))
        elif prefix in lowered:
            inside.append((name, char))
    starts.sort(key=lambda pair: (len(pair[0]), pair[0]))
    inside.sort(key=lambda pair: (len(pair[0]), pair[0]))
    return (starts + inside)[:limit]
