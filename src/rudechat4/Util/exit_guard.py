#!/usr/bin/env python3
"""Makes sure the process ends after the window has closed.

Python waits for every non-daemon thread before it exits. One stuck in a connect, a DNS lookup or a sound player
leaves RudeChat running with no window, and the user has to kill it. By the time ``start`` is called the servers have
been quit and the history saved, so there is nothing left to wait for.
"""
import logging
import os
import threading

GRACE_SECONDS = 5.0


def blocking_threads():
    """The names of the threads that stop Python from exiting: alive, not a daemon, and not this thread."""
    me = threading.current_thread()
    return [thread.name for thread in threading.enumerate()
            if thread.is_alive() and not thread.daemon and thread is not me
            and thread is not threading.main_thread()]


def start(code=0, grace=GRACE_SECONDS, hard_exit=os._exit, wait=None):
    """Exit with ``code`` after ``grace`` seconds if Python hasn't ended by itself, and say what was holding it.

    The timer is a daemon thread, so a normal exit is not delayed or changed by it. ``wait`` and ``hard_exit``
    are for tests. Returns the thread.
    """
    wait = wait or threading.Event().wait

    def guard():
        wait(grace)
        logging.error(f"RudeChat was still running {grace:g} seconds after the window closed, so it is being "
                      f"ended. Threads that were holding it: {', '.join(blocking_threads()) or 'none found'}.")
        logging.shutdown()
        hard_exit(code)

    names = blocking_threads()
    if names:
        logging.warning(f"Closing down with threads still running: {', '.join(names)}.")
    thread = threading.Thread(target=guard, name="rudechat-exit-guard", daemon=True)
    thread.start()
    return thread
