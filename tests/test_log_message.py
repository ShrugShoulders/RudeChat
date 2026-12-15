"""Check what is written to the log files for ordinary messages and for /me actions.
No network, no GUI window and no files: the writer is replaced.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import re
import types
import unittest
from unittest import mock

from test_capabilities import make_client as base_client, RudeChatClient


def make_client():
    client = base_client()
    client.use_logging = True
    client.server = "irc.example.net"
    client.casemapping = "rfc1459"
    client.statusmsg = ""
    client.use_time_stamp = False
    client.channel_messages = {}
    client.dm_list = []
    client.joined_channels = []
    client.current_channel = "#chan"
    client.gui.irc_client = client
    client.gui.popped_out_channels = {}
    client.gui.channel_selector_list = types.SimpleNamespace(count=lambda: 0)
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.ansi_color_nickname = lambda nick: nick
    client.color_message_mentions = lambda target, message: message
    return client


def logged(client, call):
    """Run ``call`` and return the (file name, text) pairs it wrote to the log."""
    writes = []
    with mock.patch("rudechat4.rude_client.write_log_line", lambda path, text: writes.append((path, text))):
        call()
    return [(path.rsplit("/", 1)[-1], text) for path, text in writes]


def body(text):
    """The log line without its timestamp."""
    return re.sub(r"^\[[\d\- :]+\] ", "", text)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class LogLines(unittest.TestCase):
    def test_a_received_line_names_the_sender(self):
        client = make_client()
        [(_, text)] = logged(client, lambda: client.log_message("Example", "#chan", "bob", "hi"))
        self.assertEqual(body(text), "<bob> hi\n")

    def test_a_sent_line_names_you(self):
        client = make_client()
        [(_, text)] = logged(client, lambda: client.log_message("Example", "#chan", "rude", "hi", is_sent=True))
        self.assertEqual(body(text), "<rude> hi\n")

    def test_text_starting_with_a_star_is_not_an_action(self):
        client = make_client()
        [(_, text)] = logged(client, lambda: client.log_message("Example", "#chan", "bob", "* not an action"))
        self.assertEqual(body(text), "<bob> * not an action\n")

    def test_extra_lines_of_a_received_message_are_credited_to_the_sender(self):
        client = make_client()
        [(_, text)] = logged(client, lambda: client.log_message("Example", "#chan", "bob", "one\ntwo"))
        self.assertEqual(text.splitlines()[1].strip(), "<bob> two")

    def test_extra_lines_of_a_sent_message_are_credited_to_you(self):
        client = make_client()
        [(_, text)] = logged(client, lambda: client.log_message("Example", "#chan", "rude", "one\ntwo", is_sent=True))
        self.assertEqual(text.splitlines()[1].strip(), "<rude> two")

    def test_an_action_is_written_with_a_star(self):
        client = make_client()
        [(_, text)] = logged(client, lambda: client.log_message("Example", "#chan", "bob", "waves", is_action=True))
        self.assertEqual(body(text), "* bob waves\n")

    def test_logging_off_writes_nothing(self):
        client = make_client()
        client.use_logging = False
        self.assertEqual(logged(client, lambda: client.log_message("Example", "#chan", "bob", "hi")), [])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ActionsAreLogged(unittest.TestCase):
    def test_a_received_action_is_logged(self):
        client = make_client()
        writes = logged(client, lambda: asyncio.run(client.handle_action_ctcp("[01:02:03] ", "bob", "#chan", "waves")))
        self.assertEqual([body(text) for _, text in writes], ["* bob waves\n"])
        self.assertIn("%23chan", writes[0][0])

    def test_an_action_sent_to_you_is_logged_under_the_sender(self):
        client = make_client()
        client.ensure_dm_tab = lambda sender: asyncio.sleep(0)
        writes = logged(client, lambda: asyncio.run(client.handle_action_ctcp("[01:02:03] ", "bob", "rude", "waves")))
        self.assertEqual([body(text) for _, text in writes], ["* bob waves\n"])
        self.assertIn("bob", writes[0][0])

    def test_my_own_action_is_logged(self):
        client = make_client()
        client.sendable_channel = lambda: "#chan"
        client.sent = []

        async def send_user_message(message):
            client.sent.append(message)
            return True

        async def register_user_activity():
            pass

        client.send_user_message = send_user_message
        client.register_user_activity = register_user_activity
        writes = logged(client, lambda: asyncio.run(client.cmd_me(["/me", "waves", "hello"])))
        self.assertEqual([body(text) for _, text in writes], ["* rude waves hello\n"])
        self.assertEqual(client.sent, ["PRIVMSG #chan :\x01ACTION waves hello\x01"])


if __name__ == "__main__":
    unittest.main()
