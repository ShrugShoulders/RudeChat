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
import uuid
import weakref

import aiofiles

# event loop -> {path: asyncio.Lock}. A lock belongs to the loop it is used in.
_locks = weakref.WeakKeyDictionary()


def write_text_atomically_sync(path, text):
    """Replace the file at ``path`` with ``text``, as one complete version, from code that is not async.

    The text goes to a temporary file in the same folder, which is then swapped in with
    ``os.replace``. A crash or a full disk leaves the old file whole instead of cut short.
    """
    path = os.fspath(path)
    temp_path = f"{path}.{uuid.uuid4().hex}.tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(temp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp_path)
        raise


async def write_text_atomically(path, text):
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
            async with aiofiles.open(temp_path, mode="w", encoding="utf-8") as f:
                await f.write(text)
            os.replace(temp_path, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(temp_path)
            raise
