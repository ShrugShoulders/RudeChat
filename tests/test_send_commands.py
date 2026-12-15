"""Check that /mock, /cowsay and /fortune send only to a place a message can go. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import tempfile
import unittest

from test_capabilities import make_client as base_client, RudeChatClient


def make_client(channel):
    client = base_client()
    client.nickname = "rude"
    client.casemapping = "rfc1459"
    client.chantypes = ["#"]
    client.server = "irc.example.net"
    client.channel_messages = {}
    client.use_time_stamp = False
    client.current_channel = channel
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.ansi_color_nickname = lambda nick: nick
    client.get_user_mode = lambda *args: []
    client.get_mode_symbol = lambda modes: ""
    client.echoes_here = lambda channel: False
    client.display_user_modes = False
    client.mode_to_symbol = {}
    client.user_modes = {}

    async def send_user_message(message):
        client.sent.append(message)
        return True
    client.send_user_message = send_user_message

    async def append_to_channel_history(*args, **kwargs):
        pass
    client.append_to_channel_history = append_to_channel_history
    client.wrap_text = lambda text, width=100: text
    client.cowsay = lambda text: f"{text}\n(oo)"

    fortunes = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    fortunes.write("one line\nsecond line\n")
    fortunes.close()
    client.get_fortune_file = lambda name=None: fortunes.name
    client._fortunes = fortunes.name
    return client


def run(client, command):
    asyncio.run(client._run_command(command))
    os.unlink(client._fortunes)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class NoPlaceToSend(unittest.TestCase):
    def check(self, command, channel):
        client = make_client(channel)
        run(client, command)
        self.assertEqual(client.sent, [], command)
        self.assertEqual(len(client.shown), 1, command)  # Said once, not once per line.
        return client.shown[0]

    def test_nothing_selected(self):
        for command in ("/mock hello world", "/cowsay hello", "/cowsay", "/fortune"):
            self.assertIn("No channel selected", self.check(command, ""), command)

    def test_an_info_tab_is_read_only(self):
        for command in ("/mock hello world", "/cowsay hello", "/cowsay", "/fortune"):
            self.assertIn("!HELP! is a read-only tab", self.check(command, "!HELP!"), command)

    def test_the_search_tab_is_read_only(self):
        self.assertIn("read-only tab", self.check("/mock hi", "!SEARCH!"))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class PlaceToSend(unittest.TestCase):
    def test_mock_sends_to_a_channel(self):
        client = make_client("#chan")
        run(client, "/mock hello world")
        self.assertEqual(len(client.sent), 1)
        self.assertTrue(client.sent[0].startswith("PRIVMSG #chan :"))

    def test_mock_sends_to_a_private_chat(self):
        client = make_client("bob")
        run(client, "/mock hello world")
        self.assertTrue(client.sent[0].startswith("PRIVMSG bob :"))

    def test_cowsay_sends_every_line_to_the_channel(self):
        client = make_client("#chan")
        orig = asyncio.sleep

        async def no_wait(*args, **kwargs):
            pass
        asyncio.sleep = no_wait
        try:
            run(client, "/cowsay hello")
        finally:
            asyncio.sleep = orig
        self.assertEqual(client.sent, ["PRIVMSG #chan :hello", "PRIVMSG #chan :(oo)"])

    def test_fortune_sends_every_line_to_the_channel(self):
        client = make_client("#chan")
        orig = asyncio.sleep

        async def no_wait(*args, **kwargs):
            pass
        asyncio.sleep = no_wait
        try:
            run(client, "/fortune")
        finally:
            asyncio.sleep = orig
        self.assertEqual(client.sent, ["PRIVMSG #chan :one line", "PRIVMSG #chan :second line"])


if __name__ == "__main__":
    unittest.main()
