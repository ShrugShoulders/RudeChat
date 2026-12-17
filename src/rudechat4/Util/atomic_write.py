#!/usr/bin/env python3
"""Write a small text file so that overlapping saves can't corrupt it.

Several tasks can ask to save the same list at nearly the same moment, for example
``open_dm`` and ``close_dm`` each start a save without waiting for the other. Opening the
file for writing and writing it line by line lets one save truncate the file under another,
and leaves the tail of the longer text behind. ``write_text_atomically`` runs the saves of one
path one after another, in the order they were asked for. Each one writes its own temporary
file and swaps it in with ``os.replace``, so the file is always one complete version.
"""
import asyncio
import contextlib
import os
import stat
import uuid
import weakref

import aiofiles

# event loop -> {path: asyncio.Lock}. A lock belongs to the loop it is used in.
_locks = weakref.WeakKeyDictionary()


def write_text_atomically_sync(path, text, private=False, encoding="utf-8", newline=None):
    """Replace the file at ``path`` with ``text``, as one complete version, from code that is not async.

    The text goes to a temporary file in the same folder, which is flushed to disk and then swapped
    in with ``os.replace``. A crash or a full disk leaves the old file whole instead of cut short.

    ``private`` makes the temporary file, and so the result, readable by its owner only, from the
    moment it exists. Otherwise an existing file keeps its permissions. ``encoding`` should match the
    way the file is read. ``newline`` is as for ``open``: pass "" when ``text`` already has the line
    endings to keep, or Windows turns each "\r\n" into "\r\r\n".
    """
    path = os.fspath(path)
    temp_path = f"{path}.{uuid.uuid4().hex}.tmp"
    created = False
    try:
        # O_EXCL: never write through a file or link that is already there, and never delete one we didn't make.
        mode = 0o600 if private else 0o666
        file_descriptor = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        created = True
        with os.fdopen(file_descriptor, "w", encoding=encoding, newline=newline) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if private:
            os.chmod(temp_path, 0o600)  # Not at the mercy of the umask.
        else:
            with contextlib.suppress(OSError):
                os.chmod(temp_path, stat.S_IMODE(os.stat(path).st_mode))
        os.replace(temp_path, path)
    except BaseException:
        if created:
            with contextlib.suppress(OSError):
                os.remove(temp_path)
        raise


def make_private_dir(path):
    """Create the folder if needed, readable only by its owner, and tighten one that already exists.

    Folders from earlier versions were made with the default mode, which lets other users on the machine list
    and read what is in them. A failure to change the mode is ignored: some file systems have no modes.
    """
    os.makedirs(path, mode=0o700, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)


def touch_private(path):
    """Make sure a file exists and only its owner can read it. Content is not changed."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(descriptor)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def open_private(path, mode="w", encoding="utf-8"):
    """``open`` for a file that only its owner may read, from the moment it exists. ``mode`` is "w" or "a"."""
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode == "a" else os.O_TRUNC)
    descriptor = os.open(path, flags, 0o600)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return os.fdopen(descriptor, mode, encoding=encoding)


async def write_text_atomically(path, text, private=False):
    """Replace the file at ``path`` with ``text``, as one complete version.

    Build ``text`` before calling, from a copy of the data. The save then writes what the
    data held when it was asked for, even if the data changes while the save waits its turn.
    If the write fails the old file is left as it was and the temporary file is removed.
    """
    path = os.fspath(path)
    locks = _locks.setdefault(asyncio.get_running_loop(), {})
    async with locks.setdefault(path, asyncio.Lock()):
        temp_path = f"{path}.{uuid.uuid4().hex}.tmp"
        try:
            if private:
                touch_private(temp_path)  # Created 0600, so the text is never readable by others, not even briefly.
            async with aiofiles.open(temp_path, mode="w", encoding="utf-8") as f:
                await f.write(text)
            os.replace(temp_path, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(temp_path)
            raise
