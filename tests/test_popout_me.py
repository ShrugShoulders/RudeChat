"""``/me`` typed in a pop-out goes through the same path as in the main window."""
import asyncio
import types
import unittest
from unittest import mock

from test_echo_message import echo_client

from rudechat4.GUI import rude_popout


class Box:
    def __init__(self, text):
        self.value = text

    def text(self):
        return self.value

    def clear(self):
        self.value = ""


class PopOutMe(unittest.TestCase):
    def type_in_popout(self, client, channel, text):
        window = rude_popout.RudePopout()
        window.parentGui = types.SimpleNamespace(format_shorthand_enabled=False)
        window.irc_client, window.channel, window.input = client, channel, Box(text)
        window.shown = []
        window.insert_text = window.shown.append
        started = []
        with mock.patch.object(rude_popout, "spawn", lambda coroutine, **kwargs: started.append(coroutine)):
            window.send_one_line()
        for coroutine in started:
            asyncio.run(coroutine)
        return window

    def client(self):
        client = echo_client(echo=False)
        del client.show_text  # The real one, which writes to the pop-out
        client.writer = object()
        client.loop = None  # Only handed to spawn, which the test replaces
        client.current_channel = "#elsewhere"

        async def activity():
            pass

        client.register_user_activity = activity
        return client

    def test_the_line_is_shown_saved_and_logged(self):
        client = self.client()
        window = self.type_in_popout(client, "#x", "/me waves")
        self.assertEqual(window.shown, ["* rude waves"])
        self.assertEqual(client.channel_messages["example.net"]["#x"], ["* rude waves\n"])
        self.assertEqual(len(client.logged), 1)
        self.assertEqual(window.input.text(), "")

    def test_a_line_that_could_not_be_sent_is_not_shown_or_saved(self):
        client = self.client()

        async def refuse(message):
            return False

        client.send_user_message = refuse
        window = self.type_in_popout(client, "#x", "/me waves")
        self.assertEqual(window.shown, [])
        self.assertFalse(client.channel_messages.get("example.net", {}).get("#x"))
        self.assertEqual(client.logged, [])

    def test_in_a_dcc_chat_it_goes_over_the_chat_not_the_server(self):
        client = self.client()
        over_dcc, to_server = [], []

        async def chat_line(channel, text, action=False):
            over_dcc.append((channel, text, action))
            return True

        async def server_line(message):
            to_server.append(message)
            return True

        client.send_dcc_chat_line, client.send_user_message = chat_line, server_line
        self.type_in_popout(client, "=bob", "/me waves")
        self.assertEqual(over_dcc, [("=bob", "waves", True)])
        self.assertEqual(to_server, [])


if __name__ == "__main__":
    unittest.main()
