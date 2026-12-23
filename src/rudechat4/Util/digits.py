"""One check for text that is about to go through ``int()``."""


def is_digits(text):
    """True for a non-empty run of the ASCII digits 0 to 9.

    ``str.isdigit`` also accepts digits such as ``²`` or Arabic-Indic numerals, which ``int()`` then refuses
    with a ``ValueError``. Text from a server or another user can hold those."""
    return text.isascii() and text.isdigit()
