#!/usr/bin/env python3
"""Logs an error that nothing caught, instead of letting it end the program.

PyQt6 aborts the whole process (SIGABRT, no ``QUIT``, no saved history) when an exception escapes a Qt slot or timer
callback and ``sys.excepthook`` is still Python's own. With a hook of our own installed, PyQt calls it and the program
carries on. Most slots catch their own errors; this is for the one that doesn't.
"""
import logging
import sys
import threading


def log_unhandled(exc_type, exc, tb):
    """``sys.excepthook``: write the error and its traceback to the log. Ctrl+C is left to Python."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    logging.error("Unhandled exception: the program keeps running.", exc_info=(exc_type, exc, tb))


def log_unhandled_in_thread(args):
    """``threading.excepthook``: the same for an error that ended a thread."""
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread is not None else "unknown"
    logging.error(f"Unhandled exception in thread {name}.",
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def install():
    """Put both hooks in place. Safe to call again."""
    sys.excepthook = log_unhandled
    threading.excepthook = log_unhandled_in_thread
