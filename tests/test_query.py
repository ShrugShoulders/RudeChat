"""Check /query with and without text, for a chat that is closed and one that is open. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

from test_capabilities import make_client as base_client, RudeChatClient


def make_client(open_chats=()):
    client = base_client()
    client.casemapping = "rfc1459"
    client.nickname = "rude"
    client.server = "irc.example.net"
    client.channel_messages = {}
    client.joined_channels = ["#x", *open_chats]
    client.dm_list = list(open_chats)
    client.cap_who_for_chan = []
    client.mode_values = ["@", "+"]
    client.use_time_stamp = True
    client.use_logging = False
    client.current_channel = "#x"
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.update_gui_channel_list = lambda: None
    client.ansi_color_nickname = lambda nick: nick
    client.loop = type("Loop", (), {"create_task": lambda self, coro: coro.close()})()

    async def send_user_message(message):
        client.sent.append(message)
        return True
    client.send_user_message = send_user_message
    return client


def query(client, *words):
    asyncio.run(client.cmd_query(["/query", *words], "[12:00:00] "))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Query(unittest.TestCase):
    def test_text_is_sent_when_the_chat_is_already_open(self):
        client = make_client(open_chats=["bob"])
        query(client, "bob", "hello", "there")
        self.assertEqual(client.sent, ["PRIVMSG bob :hello there"])

    def test_the_sent_text_is_kept_in_the_chat_history(self):
        client = make_client(open_chats=["bob"])
        query(client, "bob", "hello")
        self.assertEqual(client.channel_messages["irc.example.net"]["bob"], ["[12:00:00] <rude> hello\n"])

    def test_the_chat_is_not_opened_twice(self):
        client = make_client(open_chats=["bob"])
        query(client, "bob", "hello")
        self.assertEqual(client.dm_list, ["bob"])
        self.assertEqual(client.joined_channels, ["#x", "bob"])
        self.assertFalse(any("Opened DM" in text for text in client.shown))

    def test_an_open_chat_in_another_case_gets_the_text(self):
        client = make_client(open_chats=["Bob"])
        client.dm_name = lambda nick: "Bob"
        query(client, "bob", "hello")
        self.assertEqual(client.sent, ["PRIVMSG Bob :hello"])

    def test_without_text_an_open_chat_is_only_reported(self):
        client = make_client(open_chats=["bob"])
        query(client, "bob")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["You already have a DM open with bob.\n"])

    def test_a_closed_chat_is_opened_and_gets_the_text(self):
        client = make_client()
        query(client, "bob", "hello")
        self.assertEqual(client.sent, ["PRIVMSG bob :hello"])
        self.assertEqual(client.joined_channels, ["#x", "bob"])
        self.assertTrue(any("Opened DM with bob" in text for text in client.shown))

    def test_a_closed_chat_without_text_is_only_opened(self):
        client = make_client()
        query(client, "bob")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.joined_channels, ["#x", "bob"])

    def test_a_status_symbol_on_the_nick_is_dropped(self):
        client = make_client(open_chats=["bob"])
        query(client, "@bob", "hello")
        self.assertEqual(client.sent, ["PRIVMSG bob :hello"])

    def test_a_failed_send_keeps_nothing(self):
        client = make_client(open_chats=["bob"])

        async def failing(message):
            return False
        client.send_user_message = failing
        query(client, "bob", "hello")
        self.assertEqual(client.channel_messages, {})

    def test_the_line_shows_when_that_chat_is_on_screen(self):
        client = make_client(open_chats=["bob"])
        client.current_channel = "bob"
        query(client, "bob", "hello")
        self.assertEqual(client.shown, ["[12:00:00] <rude> hello\n"])

    def test_the_line_stays_off_screen_when_another_chat_is_selected(self):
        client = make_client(open_chats=["bob"])
        query(client, "bob", "hello")
        self.assertEqual(client.shown, [])


if __name__ == "__main__":
    unittest.main()
