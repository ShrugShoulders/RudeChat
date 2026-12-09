"""Check that finding the asyncio loop never depends on start-up order.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import threading
import unittest

from rudechat4.Util.event_loop import current_loop


def in_fresh_thread(function):
    """Run ``function`` where no loop has been set, as on Python 3.14 before start-up sets one."""
    result = {}

    def run():
        try:
            result["value"] = function()
        except BaseException as e:
            result["error"] = e

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    if "error" in result:
        raise result["error"]
    return result["value"]


class CurrentLoop(unittest.TestCase):
    def test_makes_and_sets_a_loop_when_there_is_none(self):
        def check():
            loop = current_loop()
            same = asyncio.get_event_loop() is loop
            loop.close()
            return same

        self.assertTrue(in_fresh_thread(check))

    def test_returns_the_loop_that_was_set(self):
        def check():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            same = current_loop() is loop
            loop.close()
            return same

        self.assertTrue(in_fresh_thread(check))

    def test_returns_the_running_loop(self):
        async def check():
            return current_loop() is asyncio.get_running_loop()

        self.assertTrue(asyncio.run(check()))

    def test_repeated_calls_return_one_loop(self):
        def check():
            first, second = current_loop(), current_loop()
            first.close()
            return first is second

        self.assertTrue(in_fresh_thread(check))


if __name__ == "__main__":
    unittest.main()
