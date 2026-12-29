"""The keep-alive PING every minute must not fill the server history with PONG lines. No network, no GUI."""
import asyncio
import unittest
from unittest import mock

import irctokens

import test_notice
from test_capabilities import RudeChatClient


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Pong(unittest.TestCase):
    client = test_notice.Notices.client

    def setup(self, server="larich.oftc.net"):
        client = self.client()
        client.znc_connection = False
        client.server_lines = []
        client.add_server_message = lambda text, in_view=False, into=client.server_lines: into.append(text)
        client.gui.update_server_ping = lambda name, text: None
        client.ping_reply_shown = False

        async def send(line):
            client.sent.append(line)
        client.send_message = send
        self.server = server
        return client

    def pong(self, client, token):
        client.prtcl_PONG(irctokens.tokenise(f":{self.server} PONG {self.server} :{token}"))

    def ping(self, client, show_reply=False):
        with mock.patch("time.monotonic_ns", return_value=7):
            asyncio.run(client.ping_server(show_reply=show_reply))

    def test_the_keep_alive_answer_is_not_shown_whatever_the_server_is_called(self):
        client = self.setup("larich.oftc.net")
        for _ in range(3):
            self.ping(client)
            self.pong(client, "rc7")
        self.assertEqual(client.server_lines, [])

    def test_the_latency_is_still_timed(self):
        client = self.setup()
        pings = []
        client.gui.update_server_ping = lambda name, text: pings.append(text)
        self.ping(client)
        self.pong(client, "rc7")
        self.assertEqual(len(pings), 1)

    def test_a_typed_ping_shows_its_answer_once(self):
        client = self.setup()
        self.ping(client, show_reply=True)
        self.pong(client, "rc7")
        self.pong(client, "rc7")
        self.assertEqual(client.server_lines, ["PONG from larich.oftc.net\n"])

    def test_the_next_keep_alive_after_a_typed_ping_is_quiet_again(self):
        client = self.setup()
        self.ping(client, show_reply=True)
        self.pong(client, "rc7")
        client.server_lines.clear()
        self.ping(client)
        self.pong(client, "rc7")
        self.assertEqual(client.server_lines, [])

    def test_an_old_answer_to_our_ping_is_not_shown(self):
        client = self.setup()
        self.ping(client, show_reply=True)
        self.pong(client, "rc3")   # Answers an earlier ping
        self.assertEqual(client.server_lines, [])

    def test_a_pong_for_something_else_is_still_shown(self):
        client = self.setup()
        self.pong(client, "hello")
        self.assertEqual(client.server_lines, ["PONG from larich.oftc.net\n"])


if __name__ == "__main__":
    unittest.main()
