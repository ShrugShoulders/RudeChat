"""LoopWatch reports a held-up window thread or a slow asyncio pass, and says which."""
import time
import unittest

from rudechat4.Util.event_loop import LoopWatch, StallSampler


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

    def test_a_short_freeze_is_reported(self):
        watch, clock, said = self.make()
        self.tick(watch, clock)
        self.tick(watch, clock, work=0.5)
        self.assertEqual(len(said), 1)

    def test_the_report_says_what_was_running(self):
        clock, said = Clock(), []
        sampler = StallSampler(clock=clock)  # Not started: the test takes the look itself
        watch = LoopWatch(clock=clock, report=said.append, sampler=sampler)
        self.tick(watch, clock)

        def slow_work():
            clock.now += 2.0
            sampler.look()

        clock.now += 0.1
        watch.before()
        slow_work()
        watch.after()
        self.assertIn("Running at the time:", said[0])
        self.assertIn("slow_work", said[0])

    def test_nothing_is_noted_before_the_deadline(self):
        clock = Clock()
        sampler = StallSampler(clock=clock)
        sampler.watch(clock.now + 1)
        sampler.look()
        self.assertEqual(sampler.seen, "")

    def test_the_sampler_thread_sees_a_stalled_thread(self):
        sampler = StallSampler(every=0.01).start()
        self.addCleanup(sampler.stop)
        sampler.watch(time.monotonic())

        def stalled():
            time.sleep(0.2)

        stalled()
        self.assertIn("stalled", sampler.seen)


if __name__ == "__main__":
    unittest.main()
