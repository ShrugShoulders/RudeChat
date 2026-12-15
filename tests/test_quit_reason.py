"""Check the QUIT reason and the message shown when a read fails. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest
from unittest import mock

from test_capabilities import make_client, RudeChatClient

reason = RudeChatClient.disconnect_reason if RudeChatClient else None


class Reason(unittest.TestCase):
    def test_a_timeout_names_the_wait(self):
        self.assertEqual(reason(asyncio.TimeoutError(), 256), "Read timeout (256 seconds)")

    def test_a_connection_error_with_no_text_names_its_type(self):
        self.assertEqual(reason(ConnectionResetError()), "ConnectionResetError")
        self.assertEqual(reason(ConnectionError("No active connection")), "No active connection")

    def test_an_os_error_uses_its_system_message(self):
        self.assertEqual(reason(OSError(54, "Connection reset by peer")), "Connection reset by peer")

    def test_none_is_never_the_reason(self):
        self.assertNotIn("None", reason(OSError(None, None)))

    def test_a_timeout_without_a_wait_uses_its_type(self):
        self.assertEqual(reason(asyncio.TimeoutError()), "TimeoutError")

    def test_a_reason_is_one_short_line(self):
        out = reason(OSError(1, "bad\r\nQUIT :x   " + "y" * 500))
        self.assertNotIn("\n", out)
        self.assertNotIn("\r", out)
        self.assertLessEqual(len(out), 200)


class Raises:
    def __init__(self, client, error):
        self.client, self.error = client, error

    async def read(self, size):
        self.client.loop_running = False
        raise self.error


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ReceiveLoop(unittest.TestCase):
    def fail_with(self, error):
        client = make_client(loop_running=True, use_colors=True, _rx_leftover="", reader=None)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.reader = Raises(client, error)

        async def no_reconnect(config_file):
            pass

        client.reconnect = no_reconnect
        with mock.patch("rudechat4.rude_client.asyncio.wait_for", lambda coro, timeout: coro):
            asyncio.run(client.handle_incoming_message("unused.rudeserver"))
        return client

    def test_a_timeout_quits_with_a_reason_and_says_why(self):
        client = self.fail_with(asyncio.TimeoutError())
        self.assertEqual(client.sent, ["QUIT :Read timeout (256 seconds)"])
        self.assertEqual(client.shown, ["Disconnected: Read timeout (256 seconds)\n"])

    def test_a_connection_error_quits_with_a_reason_and_says_why(self):
        client = self.fail_with(ConnectionResetError())
        self.assertEqual(client.sent, ["QUIT :ConnectionResetError"])
        self.assertEqual(client.shown, ["Disconnected: ConnectionResetError\n"])

    def test_an_os_error_with_a_message_keeps_it(self):
        client = self.fail_with(OSError(54, "Connection reset by peer"))
        self.assertEqual(client.sent, ["QUIT :Connection reset by peer"])

    def test_no_quit_says_none(self):
        for error in (asyncio.TimeoutError(), ConnectionError(), OSError()):
            client = self.fail_with(error)
            self.assertFalse(any("None" in line for line in client.sent + client.shown), error)


if __name__ == "__main__":
    unittest.main()
