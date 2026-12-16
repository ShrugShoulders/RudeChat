#!/usr/bin/env python3
"""Background writer for chat logs.

``log_message`` runs on the GUI thread, so opening, appending to and closing a file for every
message stalls the window, most on slow disks. Callers hand a finished line to ``write_line`` and
return at once. One worker thread collects the lines that arrive close together, groups them by
file, and appends each group in a single open/write/close. The file is still closed after every
batch, so deleting or moving a log file while the app runs keeps working.
"""
import atexit
import collections
import logging
import os
import queue
import re
import threading

from rudechat4.Util.atomic_write import make_private_dir, open_private

BATCH_WINDOW = 0.05   # Seconds to keep collecting after the first line of a batch.
BATCH_LIMIT = 200     # Most lines taken in one batch.
STOP_TIMEOUT = 3      # Seconds to wait for the queue to drain at shutdown.

_queue = queue.Queue()
_lock = threading.Lock()
_thread = None
_private_dirs = set()   # Folders already made private, so each is checked once.
_failed = set()   # Files that already logged a write error, so a bad path reports once.
_STOP = object()


_UNSAFE = re.compile(r"[^\w\-\[\]{}^`|]")


def _encode(name):
    """Make ``name`` safe for a file name without ever mapping two names to the same text.

    Each unsafe character becomes ``%`` and its hex code, and ``_`` and ``%`` are never produced
    any other way, so ``#a.b`` and ``#a_b`` stay apart and so do ``#x`` and ``&x``.
    """
    return _UNSAFE.sub(lambda m: "".join(f"%{b:02X}" for b in m.group().encode("utf-8")), name)


def log_file_path(logs_directory, server, channel):
    """Return the log file for one channel or DM on one server.

    The server and the channel are joined with ``.``. The encoding escapes ``.``, so a server named
    ``a_b`` with channel ``c`` can't land in the same file as server ``a`` with channel ``b_c``.
    """
    return os.path.join(logs_directory, f"irc_log_{_encode(server)}.{_encode(channel)}.txt")


def write_line(path, text):
    """Queue ``text`` to be appended to ``path``. Never blocks and never raises."""
    _ensure_thread()
    _queue.put_nowait((path, text))


def flush_and_stop(timeout=STOP_TIMEOUT):
    """Write everything queued and stop the worker. Safe to call more than once."""
    global _thread
    with _lock:
        thread, _thread = _thread, None
    if thread is None:
        return
    _queue.put(_STOP)
    thread.join(timeout)
    if thread.is_alive():
        logging.error("Log writer did not finish before the shutdown timeout.")


def _ensure_thread():
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_run, name="rudechat-log-writer", daemon=True)
            _thread.start()


def _run():
    stopping = False
    while not stopping:
        item = _queue.get()
        if item is _STOP:
            return
        batch = collections.OrderedDict()
        batch.setdefault(item[0], []).append(item[1])
        count = 1
        # Collect what arrives within the window, but write at once once the stop signal shows up.
        while count < BATCH_LIMIT:
            try:
                item = _queue.get(timeout=BATCH_WINDOW)
            except queue.Empty:
                break
            if item is _STOP:
                stopping = True
                break
            batch.setdefault(item[0], []).append(item[1])
            count += 1
        _write_batch(batch)
    # The stop signal can arrive while lines are still queued behind it from other threads.
    leftovers = collections.OrderedDict()
    while True:
        try:
            item = _queue.get_nowait()
        except queue.Empty:
            break
        if item is not _STOP:
            leftovers.setdefault(item[0], []).append(item[1])
    if leftovers:
        _write_batch(leftovers)


def _write_batch(batch):
    for path, lines in batch.items():
        try:
            folder = os.path.dirname(path)
            if folder not in _private_dirs or not os.path.isdir(folder):
                make_private_dir(folder)  # Chat logs are for the owner only.
                _private_dirs.add(folder)
            with open_private(path, "a") as file:
                file.write("".join(lines))
            _failed.discard(path)
        except Exception as e:
            if path not in _failed:
                _failed.add(path)
                logging.error(f"Error writing chat log {path}: {e}")


atexit.register(flush_and_stop)
