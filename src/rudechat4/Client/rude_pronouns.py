#!/usr/bin/env python3
"""Optional gender-neutral rewriting of chat text.

    Text is only changed in channels listed (case-insensitive) in the
    ``pronoun_channels`` setting of the server, which
    the server config window edits. URLs are never modified.
"""
import re

_URL_RE = re.compile(r'(https?://\S+)')

def _match_case(src, repl):
    """Copy the capitalisation style of ``src`` onto ``repl``.

        All-caps stays all-caps, a leading capital stays capitalised, anything
        else is returned unchanged.
    """
    if len(src) > 1 and src.isupper():
        return repl.upper()
    if src[0].isupper():
        return repl[0].upper() + repl[1:]
    return repl

# Nouns that change after a possessive: "his husband" -> "their spouse"
_NOUN_SWAPS = {
    'husband': 'spouse', 'wife': 'spouse', 'son': 'child', 'daughter': 'child',
    'brother': 'sibling', 'sister': 'sibling',
    'boyfriend': 'partner', 'girlfriend': 'partner',
}
_NOUN_RE = re.compile(r'\b(his|her)\s+(%s)\b' % '|'.join(_NOUN_SWAPS), re.I)

# Verb agreement after he/she
_IRREGULAR = {'is': 'are', 'was': 'were', 'has': 'have', 'does': 'do', 'goes': 'go',
              "isn't": "aren't", "wasn't": "weren't", "hasn't": "haven't",
              "doesn't": "don't"}
_NOT_VERBS = {'always', 'sometimes', 'perhaps', 'as', 'this', 'thus', 'us', 'yes',
              'less', 'across', 'unless', 'towards', 'besides', 'his', 'its',
              'afterwards', 'backwards', 'forwards', 'upwards', 'downwards', 'nowadays', 'anyways'}
# Verbs whose -es is part of the stem, so only the s goes: "he aches" -> "they ache".
_KEEP_E = {'aches', 'caches'}
# The opposite case: the stem ends in a single s, so the whole -es goes: "he focuses" -> "they focus".
# Listed, because most such words keep the e: "uses", "causes", "refuses".
_DROP_ES = {'focuses', 'refocuses', 'unfocuses', 'buses', 'minibuses', 'bonuses', 'choruses', 'circuses',
            'pluses', 'minuses', 'aliases', 'biases', 'canvases', 'gases'}
_ADV = r"(?:(?:always|never|usually|often|just|also|still|really|rarely)\s+)?"
_SUBJ_VERB_RE = re.compile(r"\b(he|she)\s+(" + _ADV + r")([a-z]+(?:'t)?)\b", re.I)
_HAVE_RE = re.compile(r"\b(he|she)'s(?=\s+(?:been|got|had|gone|done|made|seen|never)\b)", re.I)

def _conjugate(verb):
    """Convert a third-person singular verb to its plural form.

        Handles irregular verbs such as ``is`` and ``has`` and common endings
        like ``-ies`` and ``-es``. Words that only look like verbs (``always``,
        ``unless`` and similar) are returned unchanged.
    """
    v = verb.lower()
    if v in _IRREGULAR:
        return _IRREGULAR[v]
    if v in _NOT_VERBS or len(v) < 3 or not v.endswith('s') or v.endswith('ss'):
        return verb
    if v.endswith('ies'):
        # "dies", "lies", "ties" and "vies" lose only the s. Longer ones change: "tries" -> "try".
        return verb[:-1] if len(v) == 4 else verb[:-3] + 'y'
    # "pushes" -> "push", "buzzes" -> "buzz". A plain -ze verb only loses the s: "sizes" -> "size".
    if v in _DROP_ES:
        return verb[:-2]
    if v not in _KEEP_E and re.search(r'(ss|sh|ch|x|zz|o)es$', v):
        return verb[:-2]
    return verb[:-1]

def _subj_verb(m):
    """Regex callback: replace ``he/she`` plus a verb with ``they`` plus the plural verb."""
    return _match_case(m.group(1), 'they') + ' ' + m.group(2) + _conjugate(m.group(3))

# "her" is an object ("I saw her") before these, otherwise possessive ("her book")
_OBJECT_NEXT = (r'(?=\s*(?:$|[.,!?;:)]|(?:to|for|with|at|on|in|about|from|and|or|but|'
                r'that|if|when|because|as|so|too|again|out|up|down|back|away|off|over|'
                r'by|into|of|a|an|the|some|this|these|those|yesterday|today|now)\b))')
_HER_OBJ_RE = re.compile(r'\bher\b' + _OBJECT_NEXT, re.I)

_SIMPLE = [
    (r"he's|she's", "they're"), (r"he'll|she'll", "they'll"), (r"he'd|she'd", "they'd"),
    (r'himself|herself', 'themself'), (r'hers', 'theirs'),
    (r'him', 'them'), (r'his|her', 'their'), (r'he|she', 'they'),
    (r'guys|gals|lads|lasses', 'folks'),
]
_SIMPLE_RE = re.compile(r'\b(%s)\b' % '|'.join(p for p, _ in _SIMPLE), re.I)
_SIMPLE_MAP = {alt: rep for pat, rep in _SIMPLE for alt in pat.split('|')}

def _simple(m):
    """Regex callback: swap a single pronoun using the lookup table, keeping its case."""
    return _match_case(m.group(0), _SIMPLE_MAP[m.group(0).lower()])

def _possessive_noun(m):
    """Regex callback: "His Wife" becomes "Their Spouse". Each word keeps its own capitalisation."""
    return _match_case(m.group(1), 'their') + m.group(0)[len(m.group(1)):len(m.group(0)) - len(m.group(2))] \
        + _match_case(m.group(2), _NOUN_SWAPS[m.group(2).lower()])

def _neutralize(text):
    """Apply every pronoun rule to one piece of text, in order.

        Order matters: possessive-plus-noun pairs, ``he's/she's`` contractions,
        subject-verb agreement, object ``her``, then the simple word swaps.
    """
    text = _NOUN_RE.sub(_possessive_noun, text)
    text = _HAVE_RE.sub(lambda m: _match_case(m.group(1), 'they') + "'ve", text)
    text = _SUBJ_VERB_RE.sub(_subj_verb, text)
    text = _HER_OBJ_RE.sub(lambda m: _match_case(m.group(0), 'them'), text)
    return _SIMPLE_RE.sub(_simple, text)

def replace_pronouns(text, channel=None, channels=None):
    """Rewrite gendered pronouns in a message when the channel opts in.

        Args:
            text: The message text.
            channel: The channel the message belongs to. If it is empty or not
                in ``channels``, the text is returned as is.
            channels: Iterable of channel names from the ``pronoun_channels``
                option. When empty or ``None``, nothing is rewritten.

        Returns:
            The rewritten text. URLs inside the text are left untouched.
    """
    allowed = {c.strip().lower() for c in (channels or ()) if c.strip()}
    if not channel or channel.lower() not in allowed:
        return text
    parts = _URL_RE.split(text)  # odd indexes are URLs: leave alone
    return ''.join(p if i % 2 else _neutralize(p) for i, p in enumerate(parts))