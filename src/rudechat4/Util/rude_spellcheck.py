#!/usr/bin/env python3
"""Spell checking for the message entry, built on pyspellchecker.

Everything runs locally. The dictionaries ship inside the pyspellchecker wheel and no text
leaves the machine.
"""
import logging
import os
import re

from rudechat4.global_variables import G_CONFIG_DIR

CUSTOM_DICTIONARY_PATH = os.path.join(G_CONFIG_DIR, "custom_dictionary.txt")

# Text that is not prose. Matches are removed from the check: URLs, e-mail addresses, #channels,
# @mentions, a leading /command, :emoji_shortcodes: and IRC colour codes.
_IGNORED_SPANS = re.compile(
    r"""
    [a-z][a-z0-9+.-]*://\S+
    | www\.\S+
    | \S+@\S+\.\S+
    | (?<!\S)[\#&@]\S+
    | ^/\S+
    | :[\w+-]+:
    | \x03\d{1,2}(?:,\d{1,2})?
    """,
    re.IGNORECASE | re.VERBOSE,
)
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


class SpellBackend:
    """Finds misspelled words in a line and suggests corrections.

        ``nick_provider`` returns the nicknames to treat as correct. It is called on every
        check, so it always reflects the current channel. The dictionary loads on first use,
        so start-up does not wait for it.
    """

    def __init__(self, language="en", nick_provider=None):
        self.language = language
        self.nick_provider = nick_provider
        self._spell = None
        self._session_ignored = set()

    def set_language(self, language):
        """Switch dictionary. The new one loads on the next check."""
        if language != self.language:
            self.language = language
            self._spell = None

    def _load(self):
        if self._spell is not None:
            return self._spell
        from spellchecker import SpellChecker
        try:
            self._spell = SpellChecker(language=self.language)
        except Exception as e:
            logging.warning(f"Spell check language '{self.language}' is not available ({e}); using English.")
            self.language = "en"
            self._spell = SpellChecker(language="en")
        self._spell.word_frequency.load_words(self._read_custom_words())
        return self._spell

    @staticmethod
    def _read_custom_words():
        try:
            with open(CUSTOM_DICTIONARY_PATH, encoding="utf-8") as f:
                return [line.strip().lower() for line in f if line.strip()]
        except FileNotFoundError:
            return []
        except OSError as e:
            logging.error(f"Could not read the custom dictionary: {e}")
            return []

    def _known_nicks(self):
        if not self.nick_provider:
            return set()
        try:
            return {n.lower() for n in self.nick_provider()}
        except Exception as e:
            logging.error(f"Error reading nicknames for spell check: {e}")
            return set()

    @staticmethod
    def _candidate_words(text):
        """Yield ``(start, end, word)`` for each word in ``text`` that should be checked."""
        # Blank out the non-prose spans so a word that follows a colour code still starts cleanly.
        masked = _IGNORED_SPANS.sub(lambda m: " " * len(m.group()), text)
        for m in _WORD.finditer(masked):
            start, end = m.span()
            word = m.group().replace("\u2019", "'")
            if len(word) < 2 or any(c.isdigit() for c in word):
                continue
            # Acronyms and camelCase are usually names or jargon, not typos.
            if any(c.isupper() for c in word[1:]):
                continue
            yield start, end, word

    def find_misspelled(self, text):
        """Return ``[(start, end, word), ...]`` for each misspelled word in ``text``."""
        candidates = list(self._candidate_words(text))
        if not candidates:
            return []
        spell = self._load()
        skip = self._known_nicks() | self._session_ignored
        words = {w.lower() for _, _, w in candidates if w.lower() not in skip}
        unknown = spell.unknown(words) if words else set()
        return [(s, e, w) for s, e, w in candidates if w.lower() in unknown]

    def suggest(self, word, limit=5):
        """Return up to ``limit`` corrections for ``word``, most common first."""
        spell = self._load()
        candidates = spell.candidates(word.lower()) or set()
        candidates.discard(word.lower())
        ranked = sorted(candidates, key=lambda c: (-spell.word_usage_frequency(c), c))[:limit]
        if word[:1].isupper():
            ranked = [c[:1].upper() + c[1:] for c in ranked]
        return ranked

    def add_word(self, word):
        """Add ``word`` to the custom dictionary file and to the live dictionary."""
        word = word.lower()
        self._load().word_frequency.load_words([word])
        try:
            with open(CUSTOM_DICTIONARY_PATH, "a", encoding="utf-8") as f:
                f.write(word + "\n")
        except OSError as e:
            logging.error(f"Could not save '{word}' to the custom dictionary: {e}")

    def ignore_word(self, word):
        """Stop flagging ``word`` until the app restarts."""
        self._session_ignored.add(word.lower())
