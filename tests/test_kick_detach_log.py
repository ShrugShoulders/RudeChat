"""Kicks, /detach and auto join spelling, the log file of a private message, /broadcast, /quote, and what a
pop-out keeps and returns. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import types
import unittest
from unittest import mock

from test_capabilities import make_client as base_client, RudeChatClient
from test_echo_message import echo_client

try:
    from rudechat4.GUI import rude_popout
except ImportError:  # PyQt6 is not installed
    rude_popout = None


def make_client():
    client = base_client()
    client.server = "irc.example.net"
    client.casemapping = "rfc1459"
    client.channel_messages = {}
    client.joined_channels = ["#a", "#b"]
    client.detached_channels = []
    client.highlighted_channels = {}
    client.mentions = {}
    client.cap_who_for_chan = ["#a"]
    client.current_channel = "#a"
    client.update_gui_channel_list = lambda: None
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    return client


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Kicked(unittest.TestCase):
    def kicked(self):
        client = make_client()
        asyncio.run(client.remove_kicked_channel("#a"))
        return client

    def test_the_channel_is_asked_about_again(self):
        self.assertNotIn("#a", self.kicked().cap_who_for_chan)

    def test_nothing_typed_is_sent_to_it(self):
        client = self.kicked()
        self.assertIsNone(client.sendable_channel())
        self.assertTrue(client.user_send_failed)
        self.assertIn("You were kicked from #a", client.shown[-1])

    def test_typing_works_again_after_a_rejoin(self):
        client = self.kicked()
        client.joined_channels.append("#A")
        self.assertEqual(client.sendable_channel(), "#a")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Capitals(unittest.TestCase):
    def test_detach_finds_the_channel(self):
        client = make_client()
        client.joined_channels = ["#Foo"]
        asyncio.run(client.detach_channel("#foo"))
        self.assertEqual((client.joined_channels, client.detached_channels), ([], ["#Foo"]))

    def test_a_save_does_not_join_a_channel_we_are_in(self):
        client = make_client()
        client.use_auto_join, client.znc_connection = True, False
        client.auto_join_channels = ["#A", "#new"]
        client.loop = None
        client.join_channel = mock.Mock()
        client.start_who_task = lambda: None
        with mock.patch("rudechat4.Client.client_settings.spawn"):
            client.join_new_channels()
        client.join_channel.assert_called_once_with("#new", None)

    def test_a_private_message_is_logged_under_the_sender(self):
        client = make_client()
        client.use_logging = True
        with mock.patch("rudechat4.Client.client_history.log_file_path") as path, \
                mock.patch("rudechat4.Client.client_history.write_log_line"):
            client.log_message("Example", "RUDE", "bob", "hi")
        self.assertEqual(path.call_args.args[2], "bob")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Broadcast(unittest.TestCase):
    def run_broadcast(self, popped_out):
        client = echo_client(echo=False)

        async def activity():
            pass

        client.register_user_activity = activity
        window = types.SimpleNamespace(lines=[])
        window.insert_text = window.lines.append
        client.pop_out_window = lambda channel: window if popped_out else None
        client.joined_channels = ["#x"]
        asyncio.run(client.cmd_broadcast(["/broadcast", "#X", "hello"]))
        return client, window

    def test_it_is_logged_and_stored_under_the_tab(self):
        client, _ = self.run_broadcast(popped_out=False)
        self.assertEqual(len(client.logged), 1)
        self.assertEqual(len(client.channel_messages["example.net"]["#x"]), 1)

    def test_a_popped_out_channel_shows_it(self):
        _, window = self.run_broadcast(popped_out=True)
        self.assertEqual(len(window.lines), 1)
        self.assertIn("hello", window.lines[0])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Quote(unittest.TestCase):
    def quote(self, sent):
        client = echo_client(echo=False)
        shown = []
        client.show_text = lambda text, store=True: shown.append(text)

        async def send_message(message, tags=None):
            return sent

        client.send_message = send_message
        client.user_send_failed = False
        asyncio.run(client.command_parser("/quote WHOIS bob"))
        return client, "".join(shown)

    def test_a_sent_command_is_reported(self):
        client, shown = self.quote(True)
        self.assertIn("Sent raw command: WHOIS bob", shown)
        self.assertFalse(client.user_send_failed)

    def test_an_unsent_command_is_not_reported_as_sent(self):
        client, shown = self.quote(False)
        self.assertNotIn("Sent raw command", shown)
        self.assertIn("Not sent: WHOIS bob", shown)
        self.assertTrue(client.user_send_failed)


class Box:
    def __init__(self):
        self.value = ""

    def text(self):
        return self.value

    def setText(self, text):
        self.value = text


@unittest.skipIf(rude_popout is None, "PyQt6 is not available")
class PopOutBox(unittest.TestCase):
    def window(self):
        window = rude_popout.RudePopout()
        window.irc_client, window.input = types.SimpleNamespace(), Box()
        window.entry_history, window.history_index = [], 0
        return window

    def test_a_password_is_not_kept(self):
        window = self.window()
        for line in ("/msg NickServ IDENTIFY secret", "/quote PASS secret", "hello"):
            window.save_entry_history(line)
        self.assertEqual(window.entry_history, ["hello"])

    def send(self, window, text, sent):
        async def sending():
            window.irc_client.user_send_failed = not sent

        asyncio.run(window.send_or_put_back(text, sending()))

    def test_unsent_lines_come_back_in_order(self):
        window = self.window()
        self.send(window, "one", sent=False)
        self.send(window, "two", sent=False)
        self.assertEqual(window.input.text(), "one\ntwo")

    def test_a_sent_line_stays_cleared(self):
        window = self.window()
        self.send(window, "one", sent=True)
        self.assertEqual(window.input.text(), "")

    def test_newer_typing_is_not_written_over(self):
        window = self.window()
        window.input.setText("newer")
        self.send(window, "one", sent=False)
        self.assertEqual(window.input.text(), "newer")


if __name__ == "__main__":
    unittest.main()
