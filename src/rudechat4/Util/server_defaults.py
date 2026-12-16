#!/usr/bin/env python3
"""Default values for a ``.rudeserver`` file.

The shipped template, ``DefaultConfig/libera.rudeserver``, is the single source of
defaults. The client, the idle timer and the server editor all read it, so a key
missing from a user's file behaves the same everywhere.
"""
import configparser
import functools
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


@functools.lru_cache(maxsize=1)
def default_server_options():
    """Return the template's ``[IRC]`` options as a ``{name: text}`` dict."""
    parser = configparser.ConfigParser(interpolation=None)
    if not parser.read(DEFAULT_SERVER_FILE) or not parser.has_section('IRC'):
        logging.error(f"Default server config missing or unreadable: {DEFAULT_SERVER_FILE}")
        return {}
    return dict(parser['IRC'])


def server_default(option):
    """Return the template value for one option as text."""
    return default_server_options()[option]


def layered_server_config(config_file):
    """Read a server config with the template's behaviour options as the base layer."""
    config = configparser.ConfigParser(interpolation=None)
    base = {k: v for k, v in default_server_options().items() if k not in NO_DEFAULT_OPTIONS}
    config.read_dict({'IRC': base})
    config.read(config_file)
    return config
