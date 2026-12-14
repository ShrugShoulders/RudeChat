"""A saved line carries the time of the message, so a line replayed by ZNC keeps its original time.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from rudechat4.rude_client import RudeChatClient
except ImportError as e:  # PyQt6 or another GUI dependency is missing.
    RudeChatClient = None
    IMPORT_ERROR = e


def make_client():
    client = RudeChatClient.__new__(RudeChatClient)
    client.server = "irc.example.net"
    client.server_name = "Example"
    client.nickname = "rude"
    client.casemapping = "rfc1459"
    client.channel_messages = {}
    client.use_time_stamp = True
    client.current_channel = "#other"
    client.color_message_mentions = lambda target, message: message
    client.ansi_color_nickname = lambda nick: nick
    client.log_message = lambda *args, **kwargs: None
    client.is_it_a_mention = lambda message: False
    client.highlight_channel_if_not_current = lambda *args: None
    client.display_message = lambda *args, **kwargs: None
    client.pip_to_pop_out = None
    return client


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class SavedMessageTime(unittest.TestCase):
    def test_given_time_is_used(self):
        client = make_client()
        client.save_message(client.server, "#chan", "bob", "hi", "", is_sent=False, timestamp="[01:02:03] ")
        self.assertEqual(client.channel_messages[client.server]["#chan"], ["[01:02:03] <bob> hi\n"])

    def test_no_time_given_uses_now(self):
        client = make_client()
        client.save_message(client.server, "#chan", "bob", "hi", "", is_sent=False)
        line = client.channel_messages[client.server]["#chan"][0]
        self.assertRegex(line, r"^\[\d\d:\d\d:\d\d\] <bob> hi\n$")

    def test_replayed_channel_line_keeps_its_time(self):
        client = make_client()
        client.gui = type("Gui", (), {"popped_out_channels": {}})()
        asyncio.run(client.handle_channel_message("bob", "#chan", "old news", "[01:02:03] ", "", znc_privmsg=True))
        self.assertEqual(client.channel_messages[client.server]["#chan"], ["[01:02:03] <bob> old news\n"])

    def test_replayed_direct_message_keeps_its_time(self):
        client = make_client()
        client.gui = type("Gui", (), {"popped_out_channels": {}})()
        client.ensure_dm_tab = lambda sender: asyncio.sleep(0)
        asyncio.run(client.prepare_direct_message("bob", "rude", "old news", "[01:02:03] ", "", znc_privmsg=True))
        self.assertEqual(client.channel_messages[client.server]["bob"], ["[01:02:03] <bob> old news\n"])


if __name__ == "__main__":
    unittest.main()
