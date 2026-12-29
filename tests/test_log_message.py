"""Check what is written to the log files for ordinary messages and for /me actions.
No network, no GUI window and no files: the writer is replaced.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
from datetime import datetime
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
    with mock.patch("rudechat4.Client.client_history.write_log_line", lambda path, text: writes.append((path, text))):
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
        client.sendable_channel = lambda dcc_chat=False: "#chan"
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


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class SentDmHistory(unittest.TestCase):
    def client(self):
        client = make_client()
        client.server = "irc.example.net"
        client.channel_messages = {}
        client.use_time_stamp = False
        client.ansi_color_nickname = lambda nick: nick
        client.log_message = lambda *args, **kwargs: None
        return client

    def test_a_sent_line_is_kept_when_the_chat_is_not_the_selected_one(self):
        client = self.client()
        client.current_channel = "#other"
        client.user_input_dm_message("hi", "[10:00:00] ", "bob")
        self.assertEqual(client.channel_messages["irc.example.net"]["bob"], ["<rude> hi\n"])

    def test_a_sent_line_is_kept_when_nothing_is_selected(self):
        client = self.client()
        client.current_channel = ""
        client.user_input_dm_message("hi", "[10:00:00] ", "bob")
        self.assertEqual(client.channel_messages["irc.example.net"]["bob"], ["<rude> hi\n"])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class LogTime(unittest.TestCase):
    """A replayed line must be logged with the time it was sent, not the time it was replayed."""
    def client(self):
        import irctokens
        client = make_client()
        client.ignore_list = []
        client.nickname = "rude"
        client.chantypes = ["#"]
        client.mode_to_symbol = {}
        client.user_modes = {}
        client.display_user_modes = False
        client.use_time_stamp = True
        client.send_ctcp_response = True
        client.note_hostmask = lambda *args: None
        client.replace_emojis = client.replace_incoming_emojis = lambda text: text
        client.green_texter = lambda text: text
        client.notify_user_if_mentioned = lambda *args, **kwargs: asyncio.sleep(0)
        client.is_it_a_mention = lambda text: False
        client.highlight_channel_if_not_current = lambda *args: None
        client.display_message = lambda *args, **kwargs: None
        client.save_message = lambda *args, **kwargs: None
        client.auto_whois = False
        client.cap_who_for_chan = []
        client.dm_list = ["bob"]
        client.joined_channels = ["bob", "#chan"]
        client.update_gui_channel_list = lambda: None
        client.add_server_message = lambda text, in_view=False: None
        self.irctokens = irctokens
        return client

    def stamps(self, client, line):
        tokens = self.irctokens.tokenise(line)
        writes = logged(client, lambda: asyncio.run(client.prtcl_PRIVMSG(tokens)))
        return [text.split("]", 1)[0] for _, text in writes]

    def test_a_replayed_channel_line_keeps_its_time(self):
        line = "@time=2020-03-04T12:00:00.000Z :bob!u@h PRIVMSG #chan :hello"
        written = self.stamps(self.client(), line)
        expected = self.irctokens.tokenise(line).tags["time"]
        from rudechat4.Client.rude_ircutil import parse_server_time
        want = "[" + parse_server_time(expected).strftime("%Y-%m-%d %H:%M:%S")
        self.assertEqual(written, [want])
        self.assertIn("2020-03-04", written[0])

    def test_a_replayed_private_line_keeps_its_time(self):
        written = self.stamps(self.client(), "@time=2020-03-04T12:00:00.000Z :bob!u@h PRIVMSG rude :psst")
        self.assertEqual(len(written), 1)
        self.assertIn("2020-03-04", written[0])

    def test_a_replayed_action_keeps_its_time(self):
        written = self.stamps(self.client(), "@time=2020-03-04T12:00:00.000Z :bob!u@h PRIVMSG #chan :\x01ACTION waves\x01")
        self.assertEqual(len(written), 1)
        self.assertIn("2020-03-04", written[0])

    def test_a_live_line_gets_the_time_now(self):
        written = self.stamps(self.client(), ":bob!u@h PRIVMSG #chan :hello")
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0][1:5], str(datetime.now().year))

    def test_log_message_without_a_time_uses_now(self):
        client = make_client()
        writes = logged(client, lambda: client.log_message("Ex", "#chan", "bob", "hi"))
        self.assertEqual(writes[0][1][1:5], str(datetime.now().year))
