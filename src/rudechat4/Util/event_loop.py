#!/usr/bin/env python3
"""Find the asyncio loop RudeChat runs on, without depending on when it was created.

Python 3.14 stopped creating a loop on the first ``asyncio.get_event_loop()`` call, so
code that asked for one before ``__main__`` had set it up crashed at start-up.
"""
import asyncio


def current_loop():
    """Return the running loop, else the loop set for this thread, else make one and set it."""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        pass
    try:
        return asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop
