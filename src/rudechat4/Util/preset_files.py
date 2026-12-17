#!/usr/bin/env python3
"""Named presets (colour themes, window layouts): built-in ones, and the user's own as one JSON file each.

A file is ``{"name": "Mine", "<key>": {...}}``, so it can be passed around. One from someone else is only trusted
as far as the store's ``read`` accepts its values.
"""
import json
import logging
import os
import re

from rudechat4.Util import config_store
from rudechat4.Util.atomic_write import make_private_dir, write_text_atomically_sync

CUSTOM = "Custom"
MAX_FILE_BYTES = 16 * 1024
_NAME = re.compile(r"[\w ()'+-]{1,40}")
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)")  # Windows won't keep a file under these


class PresetStore:
    """``read`` turns a file's values into a preset, ``write`` a preset into those values. Both raise
    ``ValueError`` for what they can't use."""

    def __init__(self, kind, folder, key, builtins, read, write):
        self.kind, self.folder_name, self.key = kind, folder, key
        self.builtins, self._read, self._write = builtins, read, write

    def folder(self):
        return os.path.join(config_store.G_CONFIG_DIR, self.folder_name)

    def name_problem(self, name):
        """Why a preset can't be called ``name``, or None when it can."""
        if not _NAME.fullmatch(name) or name != name.strip():
            return "Use 1 to 40 letters, digits, spaces or ( ) ' + - _ characters."
        if name.casefold() in (other.casefold() for other in (*self.builtins, CUSTOM)):
            return f"'{name}' is the name of a built-in {self.kind}."
        return None

    def _read_file(self, path):
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("the file is too large")
        data = json.loads(raw.decode("utf-8-sig"))
        if (not isinstance(data, dict) or not isinstance(data.get("name"), str)
                or not isinstance(data.get(self.key), dict)):
            raise ValueError(f"it needs a name and {self.key}")
        problem = self.name_problem(data["name"])
        if problem:
            raise ValueError(problem)
        return data["name"], self._read(data[self.key])

    def _files(self):
        """``{name: (path, preset)}`` for the usable files, sorted by name. Others are logged and skipped."""
        folder, found, taken = self.folder(), {}, set()
        try:
            files = sorted(file for file in os.listdir(folder) if file.lower().endswith(".json"))
        except OSError:
            return {}
        for file in files:
            path = os.path.join(folder, file)
            try:
                name, preset = self._read_file(path)
            except (OSError, ValueError, RecursionError) as e:
                logging.warning(f"Skipping the {self.kind} file {path}: {e}")
                continue
            if name.casefold() not in taken:
                taken.add(name.casefold())
                found[name] = (path, preset)
        return {name: found[name] for name in sorted(found, key=str.casefold)}

    def own(self):
        return {name: preset for name, (_path, preset) in self._files().items()}

    def all(self):
        return {**self.builtins, **self.own()}

    def _find(self, name):
        return next(((other, path) for other, (path, _preset) in self._files().items()
                     if other.casefold() == name.casefold()), None)

    def saved_name(self, name):
        """The name of the user's preset called ``name``, whatever its capitals, or None."""
        found = self._find(name)
        return found[0] if found else None

    def save(self, name, preset):
        """Write the user's preset ``name``, replacing one of that name. Raises ``ValueError`` or ``OSError``."""
        problem = self.name_problem(name)
        if problem:
            raise ValueError(problem)
        values = self._write(preset)
        found = self._find(name)
        if found:
            path = found[1]
        else:
            make_private_dir(self.folder())
            stem = f"{name} {self.kind}" if _RESERVED.fullmatch(name) else name
            path, number = os.path.join(self.folder(), f"{stem}.json"), 1
            while os.path.exists(path):  # A file that holds another preset, or one that couldn't be read
                number += 1
                path = os.path.join(self.folder(), f"{stem} ({number}).json")
        write_text_atomically_sync(path, json.dumps({"name": name, self.key: values}, indent=2) + "\n")

    def delete(self, name):
        found = self._find(name)
        if found:
            os.remove(found[1])

    def matching(self, values, matches, preferred=None):
        """The name of a preset that ``values`` ({(section, option): text}) shows, or ``CUSTOM``. ``matches`` compares
        one value. ``preferred`` wins when it matches, as two presets can hold the same values."""
        everything = self.all()
        for name in sorted(everything, key=lambda name: name != preferred):
            if all(matches(values[key], value) for key, value in everything[name].items() if key in values):
                return name
        return CUSTOM
