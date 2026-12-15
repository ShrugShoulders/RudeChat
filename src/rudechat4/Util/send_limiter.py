"""Paces the lines the user types, so a large paste does not get them kicked for flooding.

A server has no way to say how fast it will take lines, and each one does its own thing: some let a burst
through and then queue the rest, and some close the connection with "Excess Flood". So the client keeps to
a limit of its own. It is a token bucket. The bucket holds ``burst`` lines and gains one every
``interval`` seconds, and sending a line takes one. A server that says "try again later" slows it down.
"""
import asyncio
import time


class SendLimiter:
    MAX_PENALTY = 8             # The most the interval is multiplied by after the server asks us to slow down.
    PENALTY_SECONDS = 120       # How long without a complaint before the interval goes back to normal.

    def __init__(self, burst=4, interval=1.0, clock=time.monotonic, sleep=asyncio.sleep):
        self.burst = max(1, int(burst))
        self.interval = max(0.0, float(interval))
        self.clock = clock
        self.sleep = sleep
        self.tokens = float(self.burst)
        self.stamp = clock()
        self.penalty = 1
        self.penalty_stamp = 0.0
        self.generation = 0     # Raised by cancel(). A line waiting under an older number gives up.
        self.pending = 0        # Lines waiting in acquire() right now.
        self.queued = 0         # Lines the caller has said are still to come, such as the rest of a paste.
        self._lock = None
        self._lock_loop = None

    @property
    def active(self):
        """False when the limit is off (an interval of 0), and lines go out as fast as they are sent."""
        return self.interval > 0

    def configure(self, burst, interval):
        """Apply new settings, as after /reload. The tokens already in the bucket are kept, up to the new size."""
        self.burst = max(1, int(burst))
        self.interval = max(0.0, float(interval))
        self.tokens = min(self.tokens, float(self.burst))

    def _step(self):
        return self.interval * self.penalty

    def _refill(self, now):
        if self.penalty > 1 and now - self.penalty_stamp > self.PENALTY_SECONDS:
            self.penalty = 1
        step = self._step()
        if step > 0:
            self.tokens = min(float(self.burst), self.tokens + (now - self.stamp) / step)
        self.stamp = now

    def _take(self):
        """Take a token. Returns 0 when one was there, else how many seconds until there is one."""
        self._refill(self.clock())
        if self.tokens >= 1:
            self.tokens -= 1
            return 0.0
        return (1 - self.tokens) * self._step()

    def estimate(self, lines):
        """Seconds until ``lines`` lines have gone out, if they all start now."""
        if not self.active:
            return 0.0
        self._refill(self.clock())
        return max(0.0, lines - self.tokens) * self._step()

    def _lock_here(self):
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock, self._lock_loop = asyncio.Lock(), loop
        return self._lock

    async def acquire(self):
        """Wait for a turn. Returns True when the line may go, False when it was cancelled while it waited.

        Lines go out in the order they asked: the lock hands turns on first come, first served.
        """
        if not self.active:
            return True
        generation = self.generation
        self.pending += 1
        try:
            async with self._lock_here():
                while True:
                    if generation != self.generation:
                        return False
                    wait = self._take()
                    if wait <= 0:
                        return True
                    await self.sleep(wait)
        finally:
            self.pending -= 1

    def slow_down(self):
        """The server asked us to slow down. Doubles the interval, up to MAX_PENALTY times. True when it changed."""
        self.penalty_stamp = self.clock()
        if self.penalty >= self.MAX_PENALTY:
            return False
        self.penalty = min(self.penalty * 2, self.MAX_PENALTY)
        return True

    def queue_lines(self, count):
        self.queued += count

    def line_done(self, count=1):
        self.queued = max(0, self.queued - count)

    def cancel(self):
        """Give up on every line that is waiting. Returns how many there were."""
        count = max(self.pending, self.queued)
        self.generation += 1
        self.queued = 0
        return count
