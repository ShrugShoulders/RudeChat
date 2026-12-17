#!/usr/bin/env python3
"""The one place settings are read from and written to disk.

All settings are in ``settings.json`` in the config folder::

    {"version": 1,
     "app": {"Chat": {...}, "Entry": {...}, "Lists": {...}, "Utility": {...}, "DCC": {...}, "Shortcuts": {...}},
     "nickname_colours": {...},
     "nickname_colours_backup": {...},
     "servers": {"libera": {"server": "irc.libera.chat", "port": 6697, ...}}}

The rest of the app sees each group of settings as a ``ConfigParser``, and names a server by its key under
``servers``. The file is readable by its owner only, since it holds server passwords. Before a change to the
settings, the file as it was is copied to ``settings.json.bak``. A file that can't be read is never overwritten.

Versions up to 4.2 used ``gui_config.ini``, one ``<name>.rudeserver`` per network and two nickname colour files.
``initialise`` converts those at start-up and moves them into ``old_config``. The defaults for server settings
are in ``server_defaults``.
"""
import configparser
import json
import logging
import os
import re

from rudechat4.Util.atomic_write import make_private_dir, write_text_atomically_sync
from rudechat4.Util.server_defaults import (
    DEFAULT_SERVER_FILE, default_server_options, layered_server_config, read_ini, server_default,
)
from rudechat4.global_variables import G_CONFIG_DIR, G_SOURCE_DIR

__all__ = [
    "APP", "NEW_SERVER", "SettingsError", "default_server_options", "exists", "find_server", "initialise", "new_settings",
    "problem", "read_app_settings", "read_file", "read_nickname_colors", "read_server_settings", "server_default",
    "server_exists", "server_names", "server_stamp", "set_app_option", "settings_path", "write_file",
    "write_nickname_colors",
]

VERSION = 1
SETTINGS_FILE = "settings.json"
BACKUP_FILE = "settings.json.bak"
OLD_FOLDER = "old_config"
APP = "<app>"  # Names the app settings where a server name would name a server. No server can have this name.
NEW_SERVER = "<new>"  # Likewise, a server that is still being filled in and has no name yet.
DEFAULT_APP_FILE = os.path.join(G_SOURCE_DIR, "DefaultConfig", "gui_config.ini")
_NUMBER = re.compile(r"0|-?[1-9][0-9]*")


class SettingsError(configparser.Error, ValueError):
    """``settings.json`` can't be read."""


def settings_path():
    return os.path.join(G_CONFIG_DIR, SETTINGS_FILE)


def new_settings():
    """An empty set of settings, in sections."""
    return configparser.ConfigParser(interpolation=None)


# The file

def _empty():
    return {"version": VERSION, "app": {}, "servers": {}}


def _load():
    """The whole file. A missing one is empty. Raises ``SettingsError`` when it can't be read."""
    path = settings_path()
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return _empty()
    except (OSError, ValueError) as e:  # ValueError covers bad JSON and bytes that are not UTF-8.
        raise SettingsError(f"{path} could not be read: {e}") from e

    def tables(value):
        return isinstance(value, dict) and all(isinstance(item, dict) for item in value.values())

    if not isinstance(data, dict) or not tables(data.setdefault("app", {})) or not tables(data.setdefault("servers", {})):
        raise SettingsError(f"{path} is not laid out as a RudeChat settings file.")
    return data


def _save(data):
    """Replace the file, keeping a copy of the settings it held. Raises ``SettingsError`` rather than
    overwrite a file that can't be read."""
    path = settings_path()
    if os.path.exists(path):
        current = _load()
        # Nickname colours change all the time. They must not push the last good settings out of the backup.
        if (current["app"], current["servers"]) != (data["app"], data["servers"]):
            with open(path, encoding="utf-8-sig") as handle:
                write_text_atomically_sync(os.path.join(G_CONFIG_DIR, BACKUP_FILE), handle.read(), private=True)
    make_private_dir(G_CONFIG_DIR)
    write_text_atomically_sync(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", private=True)


def problem():
    """Why the settings file can't be read, or None."""
    try:
        _load()
    except SettingsError as e:
        return str(e)
    return None


def _load_for_showing():
    """For filling a window: an unreadable file is logged and shows as empty. Saving over it is still refused."""
    try:
        return _load()
    except SettingsError as e:
        logging.error(str(e))
        return _empty()


# Between the JSON values and the settings the app reads

def _text(value):
    """A stored value as the app reads it. Spaces around it are dropped, as reading an INI file does.
    A list, such as one of channels written by hand, reads as the comma-separated text the app expects."""
    if isinstance(value, list):
        return ",".join(_text(item) for item in value)
    return "" if value is None else str(value).strip()


def _typed(text, default):
    """``text`` as a true/false or a whole number when the option's default is one, else unchanged.
    Spaces around it, such as one pasted after an address, are never stored."""
    text = text.strip()
    default = (default or "").strip()
    if default.lower() in ("true", "false") and text.lower() in ("true", "false"):
        return text.lower() == "true"
    if _NUMBER.fullmatch(default) and _NUMBER.fullmatch(text):
        return int(text)
    return text


def _app_defaults():
    parser = new_settings()
    read_ini(parser, DEFAULT_APP_FILE)
    return parser


def _app_parser(app):
    parser = new_settings()
    parser.read_dict({section: {option: _text(value) for option, value in options.items()}
                      for section, options in app.items()})
    return parser


def _app_data(parser):
    defaults = _app_defaults()
    return {section: {option: _typed(value, defaults.get(section, option, fallback=""))
                      for option, value in parser.items(section)}
            for section in parser.sections()}


def _server_parser(server):
    """A server's options are its ``[IRC]`` section. A value that is itself a table is another section."""
    sections = {"IRC": {option: _text(value) for option, value in server.items() if not isinstance(value, dict)}}
    for name, value in server.items():
        if isinstance(value, dict):
            sections[name] = {option: _text(item) for option, item in value.items()}
    parser = new_settings()
    parser.read_dict(sections)
    return parser


def _server_data(parser):
    defaults = default_server_options()
    server = {}
    for section in parser.sections():
        if section == "IRC":
            server.update({option: _typed(value, defaults.get(option)) for option, value in parser.items(section)})
        else:
            server[section] = dict(parser.items(section))
    return server


# App settings

def read_app_settings():
    """The app settings. If the file can't be read that is logged and there are none, so the defaults apply."""
    try:
        return _app_parser(_load()["app"])
    except (configparser.Error, ValueError) as e:
        logging.error(f"{e}. Using the default settings.")
        return new_settings()


def set_app_option(section, option, value):
    """Change one app setting and nothing else. Raises ``OSError`` or ``SettingsError``."""
    data = _load()
    data["app"].setdefault(section, {})[option] = _typed(value, _app_defaults().get(section, option, fallback=""))
    _save(data)


# Server settings

def server_names():
    """The names of the servers, sorted. None if the file can't be read, which is logged."""
    return sorted(_load_for_showing()["servers"])


def find_server(name):
    """The name of the server called ``name`` whatever its capitals, or None."""
    wanted = str(name).lower()
    return next((key for key in server_names() if key.lower() == wanted), None)


def server_exists(name):
    return name in _load()["servers"]


def server_stamp(name):
    """Something that changes when the server's settings do, or None when there is no such server."""
    server = _load()["servers"].get(name)
    return None if server is None else json.dumps(server, sort_keys=True)


def read_server_settings(name):
    """A server's settings over the default values. Raises ``SettingsError``."""
    return layered_server_config(_server_parser(_load()["servers"].get(name, {})))


# A group of settings, as the settings windows edit it. ``name`` is ``APP`` or a server.

def exists(name):
    data = _load()
    return bool(data["app"]) if name == APP else name in data["servers"]


def read_file(name):
    """The settings exactly as they are, with no defaults added. Missing ones are empty."""
    data = _load_for_showing()
    return _app_parser(data["app"]) if name == APP else _server_parser(data["servers"].get(name, {}))


def write_file(name, settings):
    """Replace one group of settings. Raises ``OSError`` or ``SettingsError``."""
    data = _load()
    if name == APP:
        data["app"] = _app_data(settings)
    else:
        data["servers"][name] = _server_data(settings)
    _save(data)


def rename_server(old, new, settings):
    """Save ``settings`` as ``new`` and drop ``old``, in one write. Raises ``OSError`` or ``SettingsError``."""
    data = _load()
    data["servers"].pop(old, None)
    data["servers"][new] = _server_data(settings)
    _save(data)


def delete_server(name):
    """Remove a server's settings. Raises ``OSError`` or ``SettingsError``."""
    data = _load()
    if data["servers"].pop(name, None) is not None:
        _save(data)


# Nickname colours

def _colour_key(backup):
    return "nickname_colours_backup" if backup else "nickname_colours"


def read_nickname_colors(backup=False):
    """The saved colours. Raises ``FileNotFoundError`` when none were saved, or ``SettingsError``."""
    data = _load()
    if _colour_key(backup) not in data:
        raise FileNotFoundError(f"No {_colour_key(backup)} saved yet")
    return data[_colour_key(backup)]


def write_nickname_colors(colours, backup=False):
    data = _load()
    data[_colour_key(backup)] = dict(colours)
    _save(data)


# Start-up: convert the files of earlier versions, or set up a new folder

def _read_old(path):
    """An old INI file, or None when it can't be read."""
    parser = new_settings()
    try:
        if not read_ini(parser, path):
            return None
    except (configparser.Error, UnicodeDecodeError) as e:
        logging.error(f"Could not read {path}: {e}")
        return None
    return parser


def _move_aside(path):
    folder = os.path.join(G_CONFIG_DIR, OLD_FOLDER)
    make_private_dir(folder)
    name, number = os.path.basename(path), 1
    target = os.path.join(folder, name)
    while os.path.exists(target):
        number += 1
        target = os.path.join(folder, f"{name}.{number}")
    os.replace(path, target)


# Set in settings.json while a gui_config.ini that could not be read is still waiting to be.
_APP_FILE_PENDING = "app_file_pending"


def _take_in_app(data, parser):
    """Put a repaired gui_config.ini into ``data``. A setting changed in the app since is left as it is."""
    defaults = _app_data(_app_defaults())
    for section, options in _app_data(parser).items():
        current = data["app"].setdefault(section, {})
        for option, value in options.items():
            if current.get(option) == defaults.get(section, {}).get(option):
                current[option] = value


def initialise():
    """Make sure ``settings.json`` is there, converting the files of an earlier version.

    Server files added to the folder later are taken in too. Returns a list of problems to tell the user
    about. Raises ``SettingsError`` or ``OSError`` when the app can't safely go on.
    """
    make_private_dir(G_CONFIG_DIR)
    first_time = not os.path.exists(settings_path())
    data = _empty() if first_time else _load()
    problems, converted, ignored = [], [], []
    old_servers = sorted(name for name in os.listdir(G_CONFIG_DIR) if name.endswith(".rudeserver"))

    if first_time:
        old_app = os.path.join(G_CONFIG_DIR, "gui_config.ini")
        fresh = not old_servers and not os.path.exists(old_app)
        app = None
        if os.path.exists(old_app):
            app = _read_old(old_app)
            if app is None:
                data[_APP_FILE_PENDING] = True
                problems.append("gui_config.ini could not be read, so the default app settings are used. "
                                "The file was left where it is. Once it is repaired, it is read at the next start.")
            else:
                converted.append(old_app)
        data["app"] = _app_data(app if app is not None else _app_defaults())
        for backup, file_name in ((False, "nickname_colours.json"), (True, "nickname_colours_bak.json")):
            path = os.path.join(G_CONFIG_DIR, file_name)
            try:
                with open(path, encoding="utf-8-sig") as handle:
                    colours = json.load(handle)
                if not isinstance(colours, dict):
                    raise ValueError("not a table of nicknames")
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as e:
                logging.error(f"Could not read {path}: {e}")
                problems.append(f"{file_name} could not be read. The file was left where it is.")
                continue
            data[_colour_key(backup)] = colours
            converted.append(path)
        if fresh:
            data["servers"]["libera"] = _server_data(_read_old(DEFAULT_SERVER_FILE))

    retried = False
    if not first_time and data.get(_APP_FILE_PENDING):
        old_app = os.path.join(G_CONFIG_DIR, "gui_config.ini")
        app = _read_old(old_app) if os.path.exists(old_app) else None
        if app is not None:
            _take_in_app(data, app)
            converted.append(old_app)
        if app is not None or not os.path.exists(old_app):  # Read, or removed by the user
            del data[_APP_FILE_PENDING]
            retried = True

    for file_name in old_servers:
        path = os.path.join(G_CONFIG_DIR, file_name)
        name = file_name[:-len(".rudeserver")]
        if any(key.lower() == name.lower() for key in data["servers"]):
            ignored.append((path, name))
            continue
        parser = _read_old(path)
        if parser is None or not parser.has_section("IRC"):
            problems.append(f"{file_name} could not be read, so that server is not loaded. "
                            "The file was left where it is.")
            continue
        data["servers"][name] = _server_data(parser)
        converted.append(path)

    if first_time or converted or retried:
        _save(data)
        if _load() != data:  # Nothing is moved unless it reads back as it was written.
            raise SettingsError(f"{settings_path()} did not read back as written.")
        for path in converted:
            _move_aside(path)
        if converted:
            logging.info(f"Moved your settings into {SETTINGS_FILE}. The old files are in {OLD_FOLDER}.")

    # A file for a server that already has settings is moved out of the way, so it is reported only once.
    for path, name in ignored:
        message = f"{os.path.basename(path)} was ignored: there are already settings for '{name}'."
        try:
            _move_aside(path)
            message += f" It was moved to {OLD_FOLDER}."
        except OSError as e:
            logging.error(f"Could not move {path}: {e}")
        problems.append(message)
    return problems
