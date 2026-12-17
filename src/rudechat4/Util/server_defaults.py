#!/usr/bin/env python3
"""Default values for a ``.rudeserver`` file.

The shipped template, ``DefaultConfig/libera.rudeserver``, is the single source of
defaults. The client, the idle timer and the server editor all read it, so a key
missing from a user's file behaves the same everywhere.
"""
import configparser
import functools
import locale
import logging
import os

from rudechat4.global_variables import G_SOURCE_DIR

DEFAULT_SERVER_FILE = os.path.join(G_SOURCE_DIR, "DefaultConfig", "libera.rudeserver")

# These identify the network or the user. A file that lacks them must not silently
# inherit the template's values (it would connect to Libera, or use a placeholder password).
NO_DEFAULT_OPTIONS = frozenset({
    'server_name', 'nickname', 'server', 'port', 'ssl_enabled', 'auto_join_channels', 'pronoun_channels',
    'nickserv_password', 'sasl_username', 'sasl_password', 'znc_password', 'znc_user', 'server_password',
    'proxy_host', 'proxy_username', 'proxy_password',
})


def read_ini_text(path, newline=None):
    """The text of an INI settings file, saved as UTF-8 by this version or in the system's encoding by an older
    one (cp1252 on Windows, typically). Raises ``OSError``, or ``UnicodeDecodeError`` when it is neither."""
    try:
        with open(path, encoding="utf-8-sig", newline=newline) as handle:  # -sig: Notepad may add a mark
            return handle.read()
    except UnicodeDecodeError:
        with open(path, encoding=locale.getencoding(), newline=newline) as handle:
            return handle.read()


def read_ini(parser, path):
    """``parser.read(path)`` with the encoding rule above. A file that can't be opened is skipped, as
    ``parser.read`` does. Returns True when the file was read."""
    try:
        text = read_ini_text(path)
    except OSError:
        return False
    parser.read_string(text, source=os.fspath(path))
    return True


@functools.lru_cache(maxsize=1)
def default_server_options():
    """Return the template's ``[IRC]`` options as a ``{name: text}`` dict."""
    parser = configparser.ConfigParser(interpolation=None)
    if not read_ini(parser, DEFAULT_SERVER_FILE) or not parser.has_section('IRC'):
        logging.error(f"Default server config missing or unreadable: {DEFAULT_SERVER_FILE}")
        return {}
    return dict(parser['IRC'])


def server_default(option):
    """Return the template value for one option as text."""
    return default_server_options()[option]


def layered_server_config(stored):
    """A server's ``ConfigParser`` over the template's behaviour options."""
    config = configparser.ConfigParser(interpolation=None)
    base = {k: v for k, v in default_server_options().items() if k not in NO_DEFAULT_OPTIONS}
    config.read_dict({'IRC': base})
    config.read_dict(stored)
    return config
