#!/usr/bin/env python3
"""Checks for values read from ``gui_config.ini``, so a typo can't break drawing."""
from rudechat4.shared_imports import *
from rudechat4.global_variables import *

FONT_SIZE_RANGE = (4, 96)


def checked_color(value, default, key=''):
    """Return ``value`` if Qt accepts it as a colour, otherwise ``default``.

        Qt turns an unreadable colour such as ``#ff00zz`` into an invalid colour that
        draws as black, with no error. This logs one warning that names the key and
        returns the default instead. The text is returned as written, not rewritten.
    """
    text = str(value).strip()
    if QColor(text).isValid():
        return text
    logging.warning(f"Invalid colour {text!r} for '{key}'. Using {default!r}.")
    return default


def checked_font_size(value, default, key=''):
    """Return ``value`` as an int inside ``FONT_SIZE_RANGE``, otherwise ``default``."""
    low, high = FONT_SIZE_RANGE
    try:
        size = int(str(value).strip())
    except ValueError:
        size = None
    if size is not None and low <= size <= high:
        return size
    logging.warning(f"Invalid font size {value!r} for '{key}'. It must be a whole number from {low} to {high}. Using {default}.")
    return default


def set_ini_value(text, section, option, value):
    """``text`` (an ini file) with ``option`` in ``[section]`` set to ``value``, and nothing else changed.

    Comments, order and spacing stay as they were. A missing option is added at the top of its section, and a
    missing section at the end. Line endings are kept.
    """
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    header = f"[{section}]".lower()
    start = next((i for i, line in enumerate(lines) if line.strip().lower() == header), None)
    if start is None:
        while lines and lines[-1] == "":
            lines.pop()
        lines += ["", f"[{section}]", f"{option} = {value}", ""]
        return newline.join(lines)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    for i in range(start + 1, end):
        key = lines[i].split("=", 1)[0].strip().lower() if "=" in lines[i] and not lines[i].lstrip().startswith(("#", ";")) else None
        if key == option.lower():
            lines[i] = f"{option} = {value}"
            return newline.join(lines)
    lines.insert(start + 1, f"{option} = {value}")
    return newline.join(lines)
