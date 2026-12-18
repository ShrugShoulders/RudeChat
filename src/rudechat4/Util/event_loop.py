#!/usr/bin/env python3
"""Find the asyncio loop RudeChat runs on, without depending on when it was created.

Python 3.14 stopped creating a loop on the first ``asyncio.get_event_loop()`` call, so
code that asked for one before ``__main__`` had set it up crashed at start-up.
"""
import asyncio
import logging
import time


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


# How often the Qt timer gives asyncio a pass. A reply that has arrived waits about two passes to be handled,
# which is what /ping and the server list's ping time include on top of the network.
PUMP_SECONDS = 0.01


class LoopWatch:
    """Notice when the thread that runs asyncio and the window is held up, and say which part held it.

    ``qt_update`` runs asyncio for one pass every ``interval`` seconds. If the next call comes much later
    than that, something else on the thread ran for a long time: a window slot, a repaint, a dialog.
    If one pass itself takes long, a coroutine did slow blocking work. Either way nothing is read from
    any server meanwhile, so chat arrives late although each handler is quick.
    """
    def __init__(self, interval=0.1, limit=1.0, quiet=30.0, clock=time.monotonic, report=logging.warning):
        self.interval = interval
        self.limit = limit      # Seconds of delay worth reporting.
        self.quiet = quiet      # Seconds between reports of the same kind.
        self.clock = clock
        self.report = report
        self.due = None         # When the next call should happen.
        self.began = None
        self.last = {}

    def _say(self, kind, text):
        now = self.clock()
        if now - self.last.get(kind, -self.quiet) >= self.quiet:
            self.last[kind] = now
            self.report(text)

    def before(self):
        """Call just before the asyncio pass."""
        now = self.clock()
        if self.due is not None and now - self.due > self.limit:
            self._say("outside", f"The window was busy for {now - self.due:.1f} s outside asyncio (a window slot, "
                                 f"a repaint or a dialog). Nothing was read from any server meanwhile.")
        self.began = now

    def after(self):
        """Call just after the asyncio pass."""
        now = self.clock()
        if self.began is not None and now - self.began > self.limit:
            self._say("inside", f"One asyncio pass took {now - self.began:.1f} s. A task did slow work "
                                f"without yielding. Nothing was read from any server meanwhile.")
        self.due = now + self.interval
