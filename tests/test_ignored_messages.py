"""Ignoring someone hides their lines, and unignoring brings them back where they were."""
import asyncio
import types
import unittest
from unittest import mock

import irctokens

from test_capabilities import make_client, RudeChatClient

try:
    from rudechat4.Client.client_ignored import ChatLine, pack_line, unpack_line
except ImportError:
    ChatLine = None


@unittest.skipIf(RudeChatClient is None or ChatLine is None, "GUI dependencies are missing")
class Ignored(unittest.TestCase):
    def client(self):
        client = make_client(server="irc.example.net", nickname="Me", channel_messages={}, mentions={},
                             highlighted_channels={}, dm_list=[], use_time_stamp=False, use_logging=False,
                             ignore_list=[], use_emojis=False, green_text=False, chantypes=["#"], statusmsg="",
                             display_user_modes=False)
        client.joined_channels = ["#a"]
        client.ansi_color_nickname = lambda nick: nick
        client.marks_reset()
        return client

    def said(self, client, nick, text):
        client.note_source(irctokens.tokenise(f":{nick}!u@{nick}.host PRIVMSG #a :{text}"))
        client.save_message(client.server, "#a", nick, text, '', is_sent=False)

    def while_ignored(self, client, nick, target, text):
        client.store_ignored_message(irctokens.tokenise(f":{nick}!u@{nick}.host PRIVMSG {target} :{text}"))

    def shown(self, client, tab="#a"):
        return [line.split("> ")[1].strip() for line in client.visible_lines(client.history_for(tab))]

    def test_lines_are_hidden_and_come_back_in_the_order_received(self):
        client = self.client()
        self.said(client, "amy", "one")
        self.said(client, "bob", "two")
        client.ignore_list = ["*!u@amy.host"]
        self.while_ignored(client, "amy", "#a", "three")
        self.said(client, "bob", "four")
        self.assertEqual(self.shown(client), ["two", "four"])
        client.ignore_list = []
        self.assertEqual(self.shown(client), ["one", "two", "three", "four"])

    def test_the_sender_survives_the_history_file(self):
        line = ChatLine("<amy> hi\n", "amy!u@amy.host", unseen=True)
        loaded = unpack_line(pack_line(line))
        self.assertEqual((loaded, loaded.source, loaded.unseen), (line, line.source, True))
        self.assertEqual(unpack_line("<amy> hi\n"), "<amy> hi\n")   # A line saved by an earlier version

    def test_hidden_lines_do_not_push_visible_ones_out_of_the_saved_history(self):
        client = self.client()
        client.ignore_list = ["*!u@amy.host"]
        client.HIDDEN_KEPT = 2
        lines = ["a", "b", *[ChatLine(str(n), "amy!u@amy.host") for n in range(5)], "c"]
        self.assertEqual(client.trimmed(lines, 3), ["a", "b", "3", "4", "c"])

    def test_older_lines_without_a_sender_are_matched_by_nick_and_its_known_address(self):
        client = self.client()
        client.who_user_data = {"SeeMinusMinus": {"username": "~seeminusm", "host": "24.199.110.243"}}
        client.user_hostmasks = {}
        client.user_realnames = {}
        lines = client.history_for("#a")
        lines.extend(["[00:01:02] <@\x0304SeeMinusMinus\x0F> one\n", "[00:01:03] <bob> two\n",
                      "[00:01:04] * SeeMinusMinus waves\n", "-SeeMinusMinus- psst\n", "<gone> three\n"])
        client.ignore_list = ["*!~seeminusm@24.199.110.243"]
        self.assertEqual(client.visible_lines(lines), [lines[1], lines[4]])
        client.record_old_senders()
        client.who_user_data.clear()   # They have left
        self.assertEqual(client.visible_lines(lines), [lines[1], lines[4]])
        client.ignore_list = ["gone!*@*"]
        self.assertEqual(len(client.visible_lines(lines)), 4)

    def test_ignore_takes_a_nickname_and_adds_its_hostmask(self):
        client = self.client()
        client.who_user_data = {"SeeMinusMinus": {"username": "~seeminusm", "host": "24.199.110.243"}}
        client.user_hostmasks = {}
        client.user_realnames = {}
        client.save_ignore_list = mock.AsyncMock()
        client.apply_ignore_change = mock.AsyncMock()
        client.show_text = lambda text, store=True: None
        asyncio.run(client.ignore_user(["ignore", "seeminusminus"]))
        self.assertEqual(client.ignore_list, ["*!~seeminusm@24.199.110.243"])
        asyncio.run(client.unignore_user(["unignore", "SeeMinusMinus"]))
        self.assertEqual(client.ignore_list, [])

    def test_a_private_chat_from_someone_ignored_opens_when_they_are_unignored(self):
        client = self.client()
        client.gui = types.SimpleNamespace(pop_out_windows={}, popped_out_channels={})
        client.is_displayed = lambda: False
        client.ensure_dm_tab = mock.AsyncMock()
        client.ignore_list = ["*!u@zed.host"]
        self.while_ignored(client, "zed", "Me", "psst")
        asyncio.run(client.apply_ignore_change())
        client.ensure_dm_tab.assert_not_awaited()
        client.ignore_list = []
        asyncio.run(client.apply_ignore_change())
        client.ensure_dm_tab.assert_awaited_once_with("zed")


if __name__ == "__main__":
    unittest.main()
