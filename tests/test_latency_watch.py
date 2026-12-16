"""watch_latency logs a slow handler, and chat that arrives long after the server stamped it."""
import unittest
from datetime import datetime, timedelta

import irctokens

from test_capabilities import make_client, RudeChatClient


def stamped(seconds_ago, command="PRIVMSG"):
    when = (datetime.now() - timedelta(seconds=seconds_ago)).astimezone(__import__("datetime").timezone.utc)
    stamp = when.strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}Z"
    return irctokens.tokenise(f"@time={stamp} :bob!u@h {command} #x :hi")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class WatchLatency(unittest.TestCase):
    def watch(self, tokens, took=0.0):
        import time
        client = make_client()
        with self.assertLogs(level="DEBUG") as logs:
            import logging
            logging.warning("marker")
            client.watch_latency(tokens, time.monotonic() - took)
        return client, [r.getMessage() for r in logs.records if r.getMessage() != "marker"]

    def test_a_quick_current_line_logs_nothing(self):
        _, logged = self.watch(stamped(0.2))
        self.assertEqual(logged, [])

    def test_a_slow_handler_is_logged(self):
        _, logged = self.watch(stamped(0.2), took=0.6)
        self.assertEqual(len(logged), 1)
        self.assertIn("Slow handler: PRIVMSG", logged[0])

    def test_chat_that_arrives_late_is_logged(self):
        _, logged = self.watch(stamped(20))
        self.assertEqual(len(logged), 1)
        self.assertIn("Chat is arriving", logged[0])

    def test_the_late_note_is_not_repeated_within_a_minute(self):
        import time
        client = make_client()
        with self.assertLogs(level="DEBUG") as logs:
            for _ in range(5):
                client.watch_latency(stamped(20), time.monotonic())
        late = [r for r in logs.records if "Chat is arriving" in r.getMessage()]
        self.assertEqual(len(late), 1)

    def test_a_line_that_is_not_chat_is_not_checked_for_lateness(self):
        _, logged = self.watch(stamped(60, "JOIN"))
        self.assertEqual(logged, [])

    def test_a_line_with_no_stamp_is_fine(self):
        _, logged = self.watch(irctokens.tokenise(":bob!u@h PRIVMSG #x :hi"))
        self.assertEqual(logged, [])


if __name__ == "__main__":
    unittest.main()
