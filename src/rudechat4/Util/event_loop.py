#!/usr/bin/env python3
"""Find the asyncio loop RudeChat runs on, without depending on when it was created.

Python 3.14 stopped creating a loop on the first ``asyncio.get_event_loop()`` call, so
code that asked for one before ``__main__`` had set it up crashed at start-up.
"""
import asyncio
import logging
import os
import sys
import threading
import time
import traceback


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

STALL_SECONDS = 0.3     # A hold-up this long is felt as a freeze, and is logged
STACK_DEPTH = 8         # How many calls of what was running are logged, innermost last


def stack_of(frame):
    """``file:line function`` for the innermost calls of ``frame``. No values, so no chat text or passwords."""
    calls = traceback.StackSummary.extract(traceback.walk_stack(frame), limit=STACK_DEPTH, lookup_lines=False)
    return " > ".join(f"{os.path.basename(call.filename)}:{call.lineno} {call.name}" for call in reversed(calls))


class StallSampler:
    """Notes what one thread is running when it has not been heard from by a deadline.

    A stall can only be explained while it is going on, and the stalled thread can't do that itself, so a
    second thread looks at its stack. Where compiled code holds Python up for the whole stall, the look
    happens late and may show what came after it.
    """
    def __init__(self, thread_id=None, every=0.05, clock=time.monotonic):
        self.thread_id = thread_id or threading.get_ident()
        self.every = every
        self.clock = clock
        self.deadline = None
        self.seen = ""
        self.stopped = threading.Event()

    def start(self):
        threading.Thread(target=self._run, name="rudechat-stall-sampler", daemon=True).start()
        return self

    def stop(self):
        self.stopped.set()

    def watch(self, deadline):
        """Expect to hear from the thread again before ``deadline``, forgetting anything noted before."""
        self.seen = ""
        self.deadline = deadline

    def look(self):
        """Note the thread's stack if the deadline has passed. Only the first look after it is kept."""
        deadline = self.deadline
        if deadline is None or self.seen or self.clock() <= deadline:
            return
        frame = sys._current_frames().get(self.thread_id)
        if frame is not None:
            self.seen = stack_of(frame)

    def _run(self):
        while not self.stopped.wait(self.every):
            try:
                self.look()
            except Exception as e:
                logging.error(f"Stall sampler stopped: {e}")
                return


class LoopWatch:
    """Notice when the thread that runs asyncio and the window is held up, and say which part held it.

    ``qt_update`` runs asyncio for one pass every ``interval`` seconds. If the next call comes much later
    than that, something else on the thread ran for a long time: a window slot, a repaint, a dialog.
    If one pass itself takes long, a coroutine did slow blocking work. Either way nothing is read from
    any server meanwhile, so chat arrives late although each handler is quick.
    """
    def __init__(self, interval=0.1, limit=STALL_SECONDS, quiet=5.0, clock=time.monotonic, report=logging.warning,
                 sampler=None):
        self.sampler = sampler  # Says what was running during a stall, when given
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

    def _watch(self, deadline):
        if self.sampler is not None:
            self.sampler.watch(deadline)

    def _running(self):
        seen = self.sampler.seen if self.sampler is not None else ""
        return f" Running at the time: {seen}" if seen else ""

    def before(self):
        """Call just before the asyncio pass."""
        now = self.clock()
        if self.due is not None and now - self.due > self.limit:
            self._say("outside", f"The window was busy for {now - self.due:.1f} s outside asyncio (a window slot, "
                                 f"a repaint or a dialog). Nothing was read from any server meanwhile.{self._running()}")
        self.began = now
        self._watch(now + self.limit)

    def after(self):
        """Call just after the asyncio pass."""
        now = self.clock()
        if self.began is not None and now - self.began > self.limit:
            self._say("inside", f"One asyncio pass took {now - self.began:.1f} s. A task did slow work "
                                f"without yielding. Nothing was read from any server meanwhile.{self._running()}")
        self.due = now + self.interval
        self._watch(self.due + self.limit)
