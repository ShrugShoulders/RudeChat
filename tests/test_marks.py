"""Read markers (draft/read-marker) and deleted messages (draft/message-redaction)."""
import asyncio
import types
import unittest

import irctokens

from test_capabilities import make_client, RudeChatClient

STAMP = "2026-01-02T03:04:05.123Z"


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Base(unittest.TestCase):
    def client(self):
        client = make_client(server="irc.example.net", nickname="Me", channel_messages={}, mentions={},
                             highlighted_channels={}, dm_list=[], use_time_stamp=True, use_logging=False,
                             is_connected=True)
        client.enabled_caps = {"draft/read-marker", "draft/message-redaction"}
        client.isupport = {}
        client.joined_channels = ["#a"]
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.is_displayed = lambda: False
        client.pop_out_window = lambda tab: None
        client.ansi_color_nickname = lambda nick: nick
        client.marks_reset()
        return client

    def line(self, client, raw):
        return irctokens.tokenise(raw)


class ReadMarkers(Base):
    def reading(self, client, *tabs):
        client.tabs_being_read = lambda: list(tabs)
        asyncio.run(client.send_read_markers())
        return [line for line in client.sent if line.startswith("MARKREAD")]

    def test_the_tab_on_screen_is_marked_once_with_the_time_of_its_newest_line(self):
        client = self.client()
        client.note_msgid("#a", self.line(client, f"@time={STAMP};msgid=1 :bob!u@h PRIVMSG #a :hi"))
        self.assertEqual(self.reading(client, "#a"), [f"MARKREAD #a timestamp={STAMP}"])
        self.assertEqual(self.reading(client, "#a"), [f"MARKREAD #a timestamp={STAMP}"])   # Not sent again

    def test_a_tab_not_on_screen_is_not_marked(self):
        client = self.client()
        client.history_floor["#a"] = 1000.0
        self.assertEqual(self.reading(client), [])

    def test_nothing_is_sent_without_the_capability(self):
        client = self.client()
        client.enabled_caps = set()
        client.history_floor["#a"] = 1000.0
        self.assertEqual(self.reading(client, "#a"), [])

    def test_a_private_chat_is_asked_about_once(self):
        client = self.client()
        client.joined_channels = ["#a", "bob", "*status", "=carol"]
        self.assertEqual(self.reading(client), ["MARKREAD bob"])
        self.assertEqual(self.reading(client), ["MARKREAD bob"])

    def marked(self, client, marker):
        client.highlighted_channels = {"Example": {"#a": {"index": 0, "bg": "#000000"}}}
        client.prtcl_MARKREAD(self.line(client, f":irc.example.net MARKREAD #A {marker}"))
        return "#a" in client.highlighted_channels["Example"]

    def test_reading_elsewhere_clears_the_highlight(self):
        client = self.client()
        client.history_floor["#a"] = 1000.0
        self.assertFalse(self.marked(client, "timestamp=2026-01-01T00:00:00.000Z"))

    def test_an_older_marker_or_none_leaves_it(self):
        client = self.client()
        client.history_floor["#a"] = 4e9
        self.assertTrue(self.marked(client, "timestamp=2026-01-01T00:00:00.000Z"))
        self.assertTrue(self.marked(client, "*"))


class Deletion(Base):
    def said(self, client, msgid, nick="bob", text="secret words"):
        client.note_msgid("#a", self.line(client, f"@msgid={msgid} :{nick}!u@h PRIVMSG #a :{text}"))
        client.save_message(client.server, "#a", nick, text, "", is_sent=False, timestamp="[10:00:00] ")

    def lines(self, client):
        return client.channel_messages[client.server]["#a"]

    def client(self):
        client = super().client()
        client.color_message_mentions = lambda target, message: message
        client.mentions = {"#a": ["[10:00:00]  <bob> secret words", "[10:00:01]  <amy> other"]}
        return client

    def test_the_line_is_replaced_and_the_mention_dropped(self):
        client = self.client()
        self.said(client, "1")
        self.said(client, "2", text="kept")
        client.prtcl_REDACT(self.line(client, ":op!u@h REDACT #a 1 :spam"))
        self.assertIn("message deleted by op: spam", self.lines(client)[0])
        self.assertTrue(self.lines(client)[0].startswith("[10:00:00] <bob>"))
        self.assertNotIn("secret", self.lines(client)[0])
        self.assertIn("kept", self.lines(client)[1])
        self.assertEqual(client.mentions["#a"], ["[10:00:01]  <amy> other"])
        self.assertIsNone(client.find_message("#a", msgid="1"))

    def test_an_unknown_msgid_is_ignored(self):
        client = self.client()
        self.said(client, "1")
        before = list(self.lines(client))
        client.prtcl_REDACT(self.line(client, ":op!u@h REDACT #a nope"))
        self.assertEqual(self.lines(client), before)

    def test_delete_asks_for_your_own_last_message(self):
        client = self.client()
        self.said(client, "1", nick="Me", text="mine")
        self.said(client, "2")
        client.sendable_channel = lambda: "#a"
        asyncio.run(client.cmd_delete(["/delete", "typo", "there"]))
        asyncio.run(client.cmd_delete(["/deletefrom", "bob"], someone=True))
        self.assertEqual(client.sent, ["REDACT #a 1 :typo there", "REDACT #a 2"])

    def test_delete_says_so_when_the_server_does_not_allow_it(self):
        client = self.client()
        self.said(client, "1", nick="Me")
        client.enabled_caps = set()
        client.sendable_channel = lambda: "#a"
        asyncio.run(client.cmd_delete(["/delete"]))
        self.assertEqual(client.sent, [])
        self.assertIn("does not let", client.shown[-1])


if __name__ == "__main__":
    unittest.main()
