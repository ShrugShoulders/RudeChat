import asyncio
import sys
import unittest
from types import SimpleNamespace
from datetime import datetime
from pathlib import Path

import irctokens

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_capabilities import make_client, RudeChatClient


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class CtcpReplies(unittest.TestCase):
    def reply_to(self, line, **settings):
        client = make_client(**{'send_ctcp_response': True, **settings})
        client.message_time = lambda tokens: datetime(2026, 1, 1, 12, 0, 0)
        asyncio.run(client.handle_ctcp(irctokens.tokenise(line)))
        return client.sent

    def test_ping_echoes_the_argument_unchanged(self):
        self.assertEqual(self.reply_to(":bob!u@h PRIVMSG rude :\x01PING 1765400000.123\x01"),
                         ["NOTICE bob :\x01PING 1765400000.123\x01"])

    def test_ping_keeps_a_multi_word_argument(self):
        self.assertEqual(self.reply_to(":bob!u@h PRIVMSG rude :\x01PING a b c\x01"),
                         ["NOTICE bob :\x01PING a b c\x01"])

    def test_a_bare_ping_gets_a_bare_reply(self):
        self.assertEqual(self.reply_to(":bob!u@h PRIVMSG rude :\x01PING\x01"),
                         ["NOTICE bob :\x01PING\x01"])

    def test_a_ping_in_a_notice_is_not_answered(self):
        self.assertEqual(self.reply_to(":bob!u@h NOTICE rude :\x01PING 123\x01"), [])

    def test_no_reply_when_ctcp_responses_are_off(self):
        self.assertEqual(self.reply_to(":bob!u@h PRIVMSG rude :\x01PING 123\x01", send_ctcp_response=False), [])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ActionRouting(unittest.TestCase):
    def client(self):
        client = make_client(send_ctcp_response=True, nickname="rude", use_time_stamp=False, current_channel="#x",
                             server="irc.example.net", chantypes=["#"], activity_note_color="#008000")
        client.statusmsg = "@+"  # Set here because make_client resets the ISUPPORT values
        client.message_time = lambda tokens: datetime(2026, 1, 1, 12, 0, 0)
        client.channel_messages = {}
        client.joined_channels = ["#x"]
        client.cap_who_for_chan = []
        client.dm_list = []
        client.casefold = lambda text: text.lower()
        client.ansi_color_nickname = lambda nick: nick
        client.color_message_mentions = lambda target, text: text
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.gui = SimpleNamespace(irc_client=client, popped_out_channels={}, pop_out_windows={},
                                     channel_selector_list=SimpleNamespace(count=lambda: 0))
        client.gui_updates = 0
        client.update_gui_channel_list = lambda: setattr(client, "gui_updates", client.gui_updates + 1)
        client.saved_dms = 0

        async def save_dm_list():
            client.saved_dms += 1

        client.save_dm_list = save_dm_list
        return client

    def receive(self, client, line):
        asyncio.run(client.handle_ctcp(irctokens.tokenise(line)))

    def test_a_channel_action_is_filed_under_the_channel(self):
        client = self.client()
        self.receive(client, ":bob!u@h PRIVMSG #x :\x01ACTION waves\x01")
        self.assertEqual(client.channel_messages["irc.example.net"], {"#x": ["* bob waves\n"]})
        self.assertEqual(client.shown, ["* bob waves\n"])

    def test_a_private_action_is_filed_under_the_sender(self):
        client = self.client()
        self.receive(client, ":bob!u@h PRIVMSG rude :\x01ACTION waves\x01")
        self.assertEqual(client.channel_messages["irc.example.net"], {"bob": ["* bob waves\n"]})

    def test_a_private_action_opens_the_dm_tab(self):
        client = self.client()
        self.receive(client, ":bob!u@h PRIVMSG rude :\x01ACTION waves\x01")
        self.assertIn("bob", client.joined_channels)
        self.assertEqual(client.dm_list, ["bob"])
        self.assertEqual(client.saved_dms, 1)
        self.assertEqual(client.gui_updates, 1)
        self.assertIn("bob", client.cap_who_for_chan)

    def test_a_private_action_is_shown_when_that_chat_is_open(self):
        client = self.client()
        client.current_channel = "bob"
        self.receive(client, ":bob!u@h PRIVMSG rude :\x01ACTION waves\x01")
        self.assertEqual(client.shown, ["* bob waves\n"])

    def test_the_target_nick_is_matched_ignoring_case(self):
        client = self.client()
        self.receive(client, ":bob!u@h PRIVMSG RUDE :\x01ACTION waves\x01")
        self.assertEqual(list(client.channel_messages["irc.example.net"]), ["bob"])

    def test_a_status_prefix_is_dropped_from_a_channel_action(self):
        client = self.client()
        self.receive(client, ":bob!u@h PRIVMSG @#x :\x01ACTION waves\x01")
        self.assertEqual(list(client.channel_messages["irc.example.net"]), ["#x"])
        self.assertEqual(client.shown, ["* bob waves\n"])

    def test_an_existing_dm_is_not_added_twice(self):
        client = self.client()
        self.receive(client, ":bob!u@h PRIVMSG rude :\x01ACTION waves\x01")
        self.receive(client, ":bob!u@h PRIVMSG rude :\x01ACTION waves again\x01")
        self.assertEqual(client.joined_channels.count("bob"), 1)
        self.assertEqual(client.dm_list, ["bob"])
        self.assertEqual(len(client.channel_messages["irc.example.net"]["bob"]), 2)


if __name__ == "__main__":
    unittest.main()
