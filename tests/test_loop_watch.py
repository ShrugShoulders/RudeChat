"""LoopWatch reports a held-up window thread or a slow asyncio pass, and says which."""
import unittest

from rudechat4.Util.event_loop import LoopWatch


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class LoopWatchTests(unittest.TestCase):
    def make(self, **kwargs):
        clock, said = Clock(), []
        return LoopWatch(clock=clock, report=said.append, **kwargs), clock, said

    def tick(self, watch, clock, wait=0.1, work=0.001):
        clock.now += wait
        watch.before()
        clock.now += work
        watch.after()

    def test_a_steady_loop_says_nothing(self):
        watch, clock, said = self.make()
        for _ in range(50):
            self.tick(watch, clock)
        self.assertEqual(said, [])

    def test_a_late_call_is_reported_as_outside_asyncio(self):
        watch, clock, said = self.make()
        self.tick(watch, clock)
        self.tick(watch, clock, wait=12.0)
        self.assertEqual(len(said), 1)
        self.assertIn("outside asyncio", said[0])
        self.assertIn("11.9 s", said[0])

    def test_a_slow_pass_is_reported_as_inside_asyncio(self):
        watch, clock, said = self.make()
        self.tick(watch, clock)
        self.tick(watch, clock, work=3.0)
        self.assertEqual(len(said), 1)
        self.assertIn("One asyncio pass took 3.0 s", said[0])

    def test_the_same_kind_is_not_repeated_within_the_quiet_time(self):
        watch, clock, said = self.make(quiet=30.0)
        self.tick(watch, clock)
        for _ in range(5):
            self.tick(watch, clock, wait=5.0)
        self.assertEqual(len(said), 1)

    def test_it_reports_again_after_the_quiet_time(self):
        watch, clock, said = self.make(quiet=30.0)
        self.tick(watch, clock)
        self.tick(watch, clock, wait=5.0)
        clock.now += 40
        self.tick(watch, clock, wait=5.0)
        self.assertEqual(len(said), 2)

    def test_the_two_kinds_are_counted_apart(self):
        watch, clock, said = self.make()
        self.tick(watch, clock)
        self.tick(watch, clock, wait=5.0, work=5.0)
        self.assertEqual(len(said), 2)


if __name__ == "__main__":
    unittest.main()
