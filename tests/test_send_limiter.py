import asyncio
import configparser
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import irctokens
from rudechat4.Util.send_limiter import SendLimiter
from test_capabilities import make_client, RudeChatClient


class Clock:
    """A clock the test moves by hand, and a sleep that moves it."""

    def __init__(self):
        self.now = 0.0
        self.slept = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds
        await asyncio.sleep(0)  # A real sleep lets other tasks run.


def limiter(burst=4, interval=1.0):
    clock = Clock()
    return SendLimiter(burst, interval, clock=clock, sleep=clock.sleep), clock


class Bucket(unittest.TestCase):
    def test_a_burst_goes_out_at_once_and_the_next_line_waits(self):
        lim, clock = limiter()

        async def go():
            return [await lim.acquire() for _ in range(6)]

        self.assertEqual(asyncio.run(go()), [True] * 6)
        self.assertEqual(clock.slept, [1.0, 1.0])  # Lines 5 and 6.

    def test_a_pause_fills_the_bucket_again(self):
        lim, clock = limiter()

        async def go():
            for _ in range(4):
                await lim.acquire()
            clock.now += 10
            for _ in range(4):
                await lim.acquire()

        asyncio.run(go())
        self.assertEqual(clock.slept, [])

    def test_the_estimate_counts_the_burst(self):
        lim, _ = limiter()
        self.assertEqual(lim.estimate(4), 0)
        self.assertEqual(lim.estimate(10), 6)

    def test_an_interval_of_zero_means_no_limit(self):
        lim, clock = limiter(interval=0)
        self.assertFalse(lim.active)

        async def go():
            return [await lim.acquire() for _ in range(50)]

        self.assertEqual(set(asyncio.run(go())), {True})
        self.assertEqual(clock.slept, [])

    def test_lines_go_out_in_the_order_they_asked(self):
        lim, _ = limiter(burst=1)
        order = []

        async def send(name):
            await lim.acquire()
            order.append(name)

        async def go():
            await asyncio.gather(*(send(n) for n in "abcde"))

        asyncio.run(go())
        self.assertEqual(order, list("abcde"))

    def test_new_settings_keep_the_tokens_up_to_the_new_size(self):
        lim, _ = limiter(burst=10)
        lim.configure(2, 1.0)
        self.assertEqual(lim.tokens, 2)


class Cancelling(unittest.TestCase):
    def test_cancel_stops_the_lines_that_are_waiting(self):
        lim, _ = limiter(burst=1)
        results = []

        async def send():
            results.append(await lim.acquire())

        async def go():
            tasks = [asyncio.ensure_future(send()) for _ in range(4)]
            await asyncio.sleep(0)  # The first goes out, the rest wait.
            count = lim.cancel()
            await asyncio.gather(*tasks)
            return count

        count = asyncio.run(go())
        self.assertEqual(count, 3)
        self.assertEqual(sorted(results, key=str), [False, False, False, True])

    def test_a_line_sent_after_a_cancel_goes_out(self):
        lim, _ = limiter()
        lim.cancel()
        self.assertTrue(asyncio.run(lim.acquire()))

    def test_cancel_counts_the_lines_the_caller_still_has(self):
        lim, _ = limiter()
        lim.queue_lines(20)
        lim.line_done(5)
        self.assertEqual(lim.cancel(), 15)
        self.assertEqual(lim.queued, 0)


class Penalty(unittest.TestCase):
    def test_slowing_down_doubles_the_interval_up_to_a_limit(self):
        lim, _ = limiter()
        steps = []
        while lim.slow_down():
            steps.append(lim.penalty)
        self.assertEqual(steps, [2, 4, 8])
        self.assertFalse(lim.slow_down())

    def test_the_interval_is_longer_while_slowed(self):
        lim, clock = limiter(burst=1)

        async def go():
            await lim.acquire()
            lim.slow_down()
            await lim.acquire()

        asyncio.run(go())
        self.assertEqual(clock.slept, [2.0])

    def test_it_goes_back_to_normal_after_a_quiet_time(self):
        lim, clock = limiter()
        lim.slow_down()
        clock.now += SendLimiter.PENALTY_SECONDS + 1
        lim.estimate(1)
        self.assertEqual(lim.penalty, 1)


class InTheClient(unittest.TestCase):
    def client(self, interval_ms=1000):
        client = make_client(send_burst=1, send_interval_ms=interval_ms)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.cap_reset()
        client.send_limiter, client.clock = limiter(burst=1, interval=interval_ms / 1000)
        return client

    def test_a_typed_line_waits_for_its_turn(self):
        client = self.client()

        async def go():
            for text in "abc":
                await client.send_user_message(f"PRIVMSG #x :{text}")

        asyncio.run(go())
        self.assertEqual(client.sent, ["PRIVMSG #x :a", "PRIVMSG #x :b", "PRIVMSG #x :c"])
        self.assertEqual(client.send_limiter.clock.slept, [1.0, 1.0])

    def test_protocol_lines_are_never_held_back(self):
        client = self.client()

        async def go():
            await client.send_user_message("PRIVMSG #x :a")
            await client.send_message("PONG :x")
            await client.send_message("PONG :y")

        asyncio.run(go())
        self.assertEqual(client.send_limiter.clock.slept, [])

    def test_a_cancelled_line_is_dropped_without_putting_the_text_back(self):
        client = self.client()
        client.user_send_failed = False
        client.send_limiter.cancel()
        client.send_limiter.generation -= 1  # Cancelled before the call started: not this line.
        results = []

        async def go():
            client.send_limiter.tokens = 0
            task = asyncio.ensure_future(client.send_user_message("PRIVMSG #x :late"))
            await asyncio.sleep(0)
            client.send_limiter.cancel()
            results.append(await task)

        asyncio.run(go())
        self.assertEqual(results, [False])
        self.assertEqual(client.sent, [])
        self.assertFalse(client.user_send_failed)

    def test_settings_are_read_again_on_every_line(self):
        client = self.client()
        client.send_interval_ms = 0

        async def go():
            for text in "abc":
                await client.send_user_message(f"PRIVMSG #x :{text}")

        asyncio.run(go())
        self.assertEqual(client.send_limiter.clock.slept, [])

    def test_a_try_again_reply_slows_it_down_and_says_so_once(self):
        client = self.client()
        client.bprtcl_to_server_text = None

        async def run():
            for _ in range(2):
                await client.bprtcl_to_server(irctokens.tokenise(":irc.x 263 rude PRIVMSG :Please wait a while and try again."))

        asyncio.run(run())
        self.assertEqual(client.send_limiter.penalty, 4)
        self.assertEqual(sum("slow down" in text for text in client.shown), 2)

    def test_cancel_command_reports_the_count(self):
        client = self.client()
        client.cmd_cancel()
        client.send_limiter.queue_lines(7)
        client.cmd_cancel()
        self.assertEqual(client.shown, ["Nothing is waiting to be sent.\n", "Stopped. 7 lines will not be sent.\n"])

    def test_pace_only_sleeps_when_the_limiter_is_off(self):
        client = self.client(interval_ms=1000)
        slept = []
        original = asyncio.sleep

        async def fake(seconds):
            slept.append(seconds)

        asyncio.sleep = fake
        try:
            asyncio.run(client.pace(0.7))
            client.send_limiter.configure(1, 0)
            asyncio.run(client.pace(0.7))
        finally:
            asyncio.sleep = original
        self.assertEqual(slept, [0.7])


class Settings(unittest.TestCase):
    def config(self, **options):
        config = configparser.ConfigParser(interpolation=None)
        from rudechat4.Util.server_defaults import default_server_options
        config.read_dict({'IRC': {k: v for k, v in default_server_options().items()}})
        for key, value in options.items():
            config['IRC'][key] = str(value)
        return config

    def test_the_template_has_the_defaults(self):
        values = RudeChatClient._reloadable_settings(self.config())
        self.assertEqual((values['send_burst'], values['send_interval_ms']), (4, 1000))

    def test_a_missing_option_uses_the_default(self):
        config = self.config()
        config.remove_option('IRC', 'send_burst')
        config.remove_option('IRC', 'send_interval_ms')
        values = RudeChatClient._reloadable_settings(config)
        self.assertEqual((values['send_burst'], values['send_interval_ms']), (4, 1000))

    def test_out_of_range_values_are_refused(self):
        for options in ({'send_burst': 0}, {'send_burst': 51}, {'send_interval_ms': -1}, {'send_interval_ms': 60001},
                        {'send_burst': 'many'}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                RudeChatClient._reloadable_settings(self.config(**options))

    def test_zero_turns_the_pacing_off(self):
        self.assertEqual(RudeChatClient._reloadable_settings(self.config(send_interval_ms=0))['send_interval_ms'], 0)


if __name__ == "__main__":
    unittest.main()
