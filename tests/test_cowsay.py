"""The cow must say short, empty and multi-paragraph text without raising."""
import asyncio
import re
import unittest
from unittest import mock

from test_capabilities import make_client, RudeChatClient

REAL_SLEEP = asyncio.sleep


def plain(text):
    return re.sub(r"\x03\d{0,2}|\x0F", "", text)


class Say(unittest.TestCase):
    def say(self, message):
        return plain(make_client().cowsay(message)).split("\n")

    def test_short_messages_with_a_space(self):
        for message in ("a b", "ab", "a", "hi!", "a b c", "x y"):
            lines = self.say(message)
            body = "\n".join(lines)
            for word in message.split():
                self.assertIn(word, body, message)

    def test_a_short_message_stays_on_one_line(self):
        lines = self.say("a b")
        self.assertTrue(any("a b" in line for line in lines), lines)

    def test_empty_and_blank_messages(self):
        for message in ("", " ", "\n", "  \n  "):
            lines = self.say(message)
            self.assertGreaterEqual(len(lines), 3, repr(message))

    def test_blank_lines_between_paragraphs_are_kept(self):
        lines = self.say("first paragraph here\n\nsecond paragraph here")
        self.assertTrue(any(re.fullmatch(r"\| +\|", line) for line in lines), lines)

    def test_a_long_message_still_wraps(self):
        client = make_client()
        lines = plain(client.cowsay(client.wrap_text("word " * 30))).split("\n")
        self.assertTrue(all(len(line) <= 110 for line in lines), lines)

    def test_the_box_is_even(self):
        lines = self.say("hello brave new world, this is a sentence")
        widths = {len(line) for line in lines if line[:2] in ("/ ", "| ", "\\ ")}
        self.assertEqual(len(widths), 1, lines)


class Command(unittest.TestCase):
    def client(self):
        client = make_client()
        client.server = "irc.example.net"
        client.channel_messages = {}
        client.use_time_stamp = False
        client.current_channel = "#chan"
        client.joined_channels = ["#chan"]
        client.sent, client.shown = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.ansi_color_nickname = lambda nick: nick
        client.get_user_mode = lambda *args: []
        client.get_mode_symbol = lambda modes: ""
        client.echoes_here = lambda channel: False
        client.sendable_channel = lambda dcc_chat=False: "#chan"
        client.fortune_match = lambda name: None

        async def send_user_message(message):
            client.sent.append(message)
            return True

        async def append_to_channel_history(*args, **kwargs):
            pass

        client.send_user_message = send_user_message
        client.append_to_channel_history = append_to_channel_history
        return client

    def run_cowsay(self, args):
        client = self.client()
        with mock.patch("rudechat4.rude_client.asyncio.sleep", lambda delay: REAL_SLEEP(0)):
            asyncio.run(client.cmd_cowsay(args))
        return client

    def test_cowsay_a_b_sends_the_cow(self):
        client = self.run_cowsay(["/cowsay", "a", "b"])
        self.assertTrue(any("a b" in plain(m) for m in client.sent), client.sent)
        self.assertEqual(client.shown, [])

    def test_an_error_is_shown_not_only_logged(self):
        client = self.client()
        client.cowsay = mock.Mock(side_effect=ValueError("boom"))
        with mock.patch("rudechat4.rude_client.asyncio.sleep", lambda delay: REAL_SLEEP(0)):
            asyncio.run(client.cmd_cowsay(["/cowsay", "a", "b"]))
        self.assertTrue(any("boom" in text for text in client.shown), client.shown)


if __name__ == "__main__":
    unittest.main()
