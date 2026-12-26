"""chathistory: asking for history, and putting the batches that come back into the tabs."""
import asyncio
import unittest
from datetime import datetime, timezone

import irctokens

from test_capabilities import make_client, RudeChatClient
from rudechat4.Client import rude_ircv3


class HistoryCase:
    def client(self, cap="chathistory", **settings):
        client = make_client(**settings)
        client.server = "example.net"
        client.channel_messages = {"example.net": {}}
        client.joined_channels = ["#chat"]
        client.cap_who_for_chan = []
        client.dm_list = []
        client.current_channel = "#chat"
        client.shown, client.sent = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.ansi_color_nickname = lambda nick: nick
        client.color_message_mentions = lambda target, text: text
        client.green_texter = lambda text: text
        client.replace_incoming_emojis = lambda text: text
        client.is_displayed = lambda: True
        client.pop_out_window = lambda channel: None
        client.use_time_stamp = False
        client.use_logging = False
        client.logged = []
        client.log_message = lambda *a, **k: client.logged.append((a, k))
        client.chathistory_limit = 100
        client.update_gui_channel_list = lambda: None
        client.save_dm_list = self.noop
        client.gui.redraw_chat = lambda tab: client.shown.append(("redraw", tab))
        client.enabled_caps.update({cap, "batch", "server-time"} if cap else set())

        async def send_message(message, tags=None):
            client.sent.append(message)
            return True

        client.send_message = send_message
        return client

    @staticmethod
    async def noop(*args, **kwargs):
        return None

    async def feed(self, client, lines):
        for line in lines:
            tokens = irctokens.tokenise(line)
            client.note_label(tokens)
            if client.collect_history_line(tokens):
                continue
            if tokens.command == "BATCH":
                client.prtcl_BATCH(tokens)
        for _ in range(5):
            await asyncio.sleep(0)

    def batch(self, ref, target, messages, kind="chathistory"):
        lines = [f":irc.example.net BATCH +{ref} {kind} {target}"]
        for number, (nick, text, when) in enumerate(messages, 1):
            lines.append(f"@batch={ref};time={when};msgid=m{ref}{number} :{nick}!u@h PRIVMSG {target} :{text}")
        lines.append(f":irc.example.net BATCH -{ref}")
        return lines

    def run_feed(self, client, lines):
        asyncio.run(self.feed(client, lines))

    def stored(self, client, tab="#chat"):
        return client.channel_messages["example.net"].get(tab, [])



@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ChatHistory(HistoryCase, unittest.TestCase):
    def test_the_capability_is_asked_for_by_both_names(self):
        self.assertIn("chathistory", RudeChatClient.CAP_EXTRAS)
        self.assertIn("draft/chathistory", RudeChatClient.CAP_EXTRAS)

    def test_only_one_name_is_requested(self):
        client = self.client(cap=None)
        client.server_caps.update({"chathistory": "", "draft/chathistory": "", "batch": "", "server-time": ""})
        wanted = client.cap_extras_wanted()
        self.assertIn("chathistory", wanted)
        self.assertNotIn("draft/chathistory", wanted)
        client.server_caps.pop("chathistory")
        self.assertIn("draft/chathistory", client.cap_extras_wanted())

    def test_it_needs_batch_and_server_time(self):
        client = self.client()
        self.assertTrue(client.history_active())
        client.enabled_caps.discard("batch")
        self.assertFalse(client.history_active())
        client.enabled_caps.add("batch")
        client.enabled_caps.discard("server-time")
        self.assertFalse(client.history_active())

    def test_the_draft_name_counts(self):
        self.assertTrue(self.client(cap="draft/chathistory").history_active())

    def test_the_limit_follows_the_server(self):
        client = self.client()
        self.assertEqual(client.history_limit(), 100)
        client.isupport["CHATHISTORY"] = "50"
        self.assertEqual(client.history_limit(), 50)
        client.isupport["CHATHISTORY"] = "0"   # No limit
        self.assertEqual(client.history_limit(), 100)
        client.chathistory_limit = 0
        self.assertEqual(client.history_limit(), 0)

    def test_joining_a_channel_for_the_first_time_asks_for_the_latest(self):
        client = self.client()
        asyncio.run(client.fetch_channel_history("#chat"))
        self.assertEqual(client.sent, ["CHATHISTORY LATEST #chat * 100"])

    def test_joining_again_asks_for_what_came_after_the_newest_line(self):
        client = self.client()
        client.history_floor["#chat"] = 1766145600.5
        asyncio.run(client.fetch_channel_history("#Chat"))
        self.assertEqual(client.sent, ["CHATHISTORY AFTER #Chat timestamp=2025-12-19T12:00:00.500Z 100"])

    def test_nothing_is_asked_with_the_setting_at_zero_or_without_the_capability(self):
        client = self.client()
        client.chathistory_limit = 0
        asyncio.run(client.fetch_channel_history("#chat"))
        self.assertEqual(client.sent, [])
        client = self.client(cap=None)
        asyncio.run(client.fetch_channel_history("#chat"))
        self.assertEqual(client.sent, [])

    def test_a_batch_is_stored_in_order_after_a_heading(self):
        client = self.client()
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "first", "2026-12-19T10:00:00.000Z"),
                                                         ("amy", "second", "2026-12-19T10:00:05.000Z")]))
        stored = self.stored(client)
        self.assertIn("2 messages", stored[0])
        self.assertEqual(stored[1:], ["<bob> first\n", "<amy> second\n"])

    def test_it_is_drawn_when_the_tab_is_on_screen(self):
        client = self.client()
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "hello", "2026-12-19T10:00:00.000Z")]))
        self.assertIn("<bob> hello\n", client.shown)

    def test_it_is_not_drawn_in_another_tab(self):
        client = self.client()
        client.current_channel = "#other"
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "hello", "2026-12-19T10:00:00.000Z")]))
        self.assertEqual(client.shown, [])
        self.assertEqual(len(self.stored(client)), 2)

    def test_history_makes_no_sound_and_no_mention(self):
        client = self.client()
        client.mentions = {}
        client.use_beep_noise = True

        async def alert(*args, **kwargs):
            raise AssertionError("history must not alert")

        client.trigger_beep_notification = client.notify_user_of_mention = alert
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "rude: hello", "2026-12-19T10:00:00.000Z")]))
        self.assertEqual(client.mentions, {})

    def test_the_newest_time_is_remembered_for_the_next_catch_up(self):
        client = self.client()
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "a", "2026-12-19T10:00:00.000Z"), ("amy", "b", "2026-12-19T10:00:09.000Z")]))
        self.assertEqual(client.history_floor["#chat"], datetime(2026, 12, 19, 10, 0, 9, tzinfo=timezone.utc).timestamp())

    def test_a_line_seen_live_is_not_shown_again_by_msgid(self):
        client = self.client()
        live = irctokens.tokenise("@msgid=mh11;time=2026-12-19T10:00:00.000Z :bob!u@h PRIVMSG #chat :hello")
        client.note_msgid("#chat", live)
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "hello", "2026-12-19T10:00:00.000Z"), ("amy", "new", "2026-12-19T10:00:01.000Z")]))
        self.assertEqual(self.stored(client)[1:], ["<amy> new\n"])

    def test_the_same_batch_twice_shows_once(self):
        client = self.client()
        for ref in ("h1", "h1"):
            asyncio.run(client.request_history("latest", "#chat", "*"))
            self.run_feed(client, self.batch(ref, "#chat", [("bob", "hello", "2026-12-19T10:00:00.000Z")]))
        self.assertEqual(sum("hello" in line for line in self.stored(client)), 1)

    def test_ignored_users_are_kept_but_hidden(self):
        client = self.client()
        client.ignore_list = ["bob!*@*"]
        client.casemapping = "rfc1459"
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "spam", "2026-12-19T10:00:00.000Z"), ("amy", "hi", "2026-12-19T10:00:01.000Z")]))
        self.assertEqual(client.visible_lines(self.stored(client)[1:]), ["<amy> hi\n"])
        client.ignore_list = []
        self.assertEqual(client.visible_lines(self.stored(client)[1:]), ["<bob> spam\n", "<amy> hi\n"])

    def test_actions_and_notices_are_formatted(self):
        client = self.client()
        asyncio.run(client.request_history("latest", "#chat", "*"))
        lines = [":s BATCH +h1 chathistory #chat",
                 "@batch=h1;time=2026-12-19T10:00:00.000Z :bob!u@h PRIVMSG #chat :\x01ACTION waves\x01",
                 "@batch=h1;time=2026-12-19T10:00:01.000Z :srv!u@h NOTICE #chat :maintenance",
                 "@batch=h1;time=2026-12-19T10:00:02.000Z :bob!u@h PRIVMSG #chat :\x01VERSION\x01",
                 ":s BATCH -h1"]
        self.run_feed(client, lines)
        self.assertEqual(self.stored(client)[1:], ["* bob waves\n", "-srv- maintenance\n"])

    def test_old_lines_say_their_date(self):
        client = self.client()
        client.use_time_stamp = True
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "old", "2020-01-02T10:00:00.000Z")]))
        self.assertRegex(self.stored(client)[1], r"^\[01-0[12] \d\d:\d\d:\d\d\] <bob> old")

    def test_scrollback_goes_before_the_lines_already_there_and_redraws(self):
        client = self.client()
        client.channel_messages["example.net"]["#chat"] = ["<amy> newer\n"]
        asyncio.run(client.request_history("before", "#chat", "timestamp=2026-12-19T10:00:00.000Z"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "older", "2026-12-19T09:00:00.000Z")]))
        stored = self.stored(client)
        self.assertEqual((stored[1], stored[2]), ("<bob> older\n", "<amy> newer\n"))
        self.assertIn(("redraw", "#chat"), client.shown)

    def test_scrollback_with_nothing_more_says_so(self):
        client = self.client()
        asyncio.run(client.request_history("before", "#chat", "timestamp=2026-12-19T10:00:00.000Z"))
        self.run_feed(client, self.batch("h1", "#chat", []))
        self.assertIn("No more history", client.shown[0])

    def test_a_window_into_the_middle_is_shown_but_not_stored(self):
        client = self.client()
        asyncio.run(client.request_history("around", "#chat", "msgid=abc"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "mid", "2026-12-19T10:00:00.000Z")]))
        self.assertEqual(self.stored(client), [])
        self.assertIn("<bob> mid\n", client.shown)

    def test_a_private_chat_gets_a_tab(self):
        client = self.client()
        asyncio.run(client.request_history("latest", "bob", "*"))
        self.run_feed(client, self.batch("h1", "bob", [("bob", "psst", "2026-12-19T10:00:00.000Z")]))
        self.assertIn("bob", client.joined_channels)
        self.assertIn("<bob> psst\n", self.stored(client, "bob"))

    def test_a_full_catch_up_page_asks_for_the_next_one(self):
        client = self.client()
        client.chathistory_limit = 2
        asyncio.run(client.request_history("after", "#chat", "timestamp=2026-12-19T09:00:00.000Z", pages=3))
        client.sent.clear()
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "a", "2026-12-19T10:00:00.000Z"), ("amy", "b", "2026-12-19T10:00:07.250Z")]))
        self.assertEqual(client.sent, ["CHATHISTORY AFTER #chat timestamp=2026-12-19T10:00:07.250Z 2"])

    def test_a_short_page_ends_the_catch_up(self):
        client = self.client()
        client.chathistory_limit = 5
        asyncio.run(client.request_history("after", "#chat", "timestamp=2026-12-19T09:00:00.000Z", pages=3))
        client.sent.clear()
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "a", "2026-12-19T10:00:00.000Z")]))
        self.assertEqual(client.sent, [])

    def test_the_pages_are_limited(self):
        client = self.client()
        client.chathistory_limit = 1
        asyncio.run(client.request_history("after", "#chat", "timestamp=2026-12-19T09:00:00.000Z", pages=1))
        client.sent.clear()
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "a", "2026-12-19T10:00:00.000Z")]))
        self.assertEqual(client.sent, [])

    def test_a_refused_request_stops_waiting(self):
        client = self.client()
        asyncio.run(client.request_history("latest", "#chat", "*"))
        client.history_failed(irctokens.tokenise(":s FAIL CHATHISTORY INVALID_TARGET #chat :Messages could not be retrieved"))
        self.assertEqual(client.history_pending["#chat"], [])

    def test_a_logged_history_line_keeps_its_own_time(self):
        client = self.client()
        client.use_logging = True
        asyncio.run(client.request_history("latest", "#chat", "*"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "a", "2026-12-19T10:00:00.000Z")]))
        self.assertEqual(len(client.logged), 1)
        self.assertIsNotNone(client.logged[0][1]["when"])

    def test_scrollback_is_not_logged_again(self):
        client = self.client()
        client.use_logging = True
        asyncio.run(client.request_history("before", "#chat", "timestamp=2026-12-19T10:00:00.000Z"))
        self.run_feed(client, self.batch("h1", "#chat", [("bob", "a", "2026-12-19T09:00:00.000Z")]))
        self.assertEqual(client.logged, [])

    def test_the_targets_batch_fetches_only_private_chats(self):
        client = self.client()
        lines = [":s BATCH +t1 chathistory-targets",
                 "@batch=t1 :s CHATHISTORY TARGETS #chat 2026-12-19T10:00:00.000Z",
                 "@batch=t1 :s CHATHISTORY TARGETS bob 2026-12-19T10:00:00.000Z",
                 ":s BATCH -t1"]
        self.run_feed(client, lines)
        self.assertEqual(client.sent, ["CHATHISTORY LATEST bob * 100"])

    def test_targets_with_a_known_floor_ask_for_what_is_new(self):
        client = self.client()
        client.history_floor["bob"] = 1766145600.0
        self.run_feed(client, [":s BATCH +t1 chathistory-targets", "@batch=t1 :s CHATHISTORY TARGETS bob 2026-12-19T10:00:00.000Z", ":s BATCH -t1"])
        self.assertEqual(client.sent, ["CHATHISTORY AFTER bob timestamp=2025-12-19T12:00:00.000Z 100"])

    def test_the_targets_request_covers_the_time_since_the_newest_line(self):
        client = self.client()
        client.history_floor["#chat"] = 1766145600.0
        asyncio.run(client.request_history_targets())
        self.assertTrue(client.sent[0].startswith("CHATHISTORY TARGETS timestamp=2025-12-19T12:00:00.000Z timestamp="))
        self.assertTrue(client.sent[0].endswith(" 50"))

    def test_without_timestamp_refs_the_targets_request_is_not_made(self):
        client = self.client()
        client.isupport["MSGREFTYPES"] = "msgid"
        asyncio.run(client.request_history_targets())
        self.assertEqual(client.sent, [])

    def test_a_server_that_only_takes_msgids_gets_the_latest(self):
        client = self.client()
        client.isupport["MSGREFTYPES"] = "msgid"
        client.history_floor["#chat"] = 1766145600.0
        asyncio.run(client.fetch_channel_history("#chat"))
        self.assertEqual(client.sent, ["CHATHISTORY LATEST #chat * 100"])

    def test_a_batch_that_never_ends_cannot_fill_memory(self):
        client = self.client()
        client.HISTORY_MAX_LINES = 3
        lines = [":s BATCH +h1 chathistory #chat"] + [f"@batch=h1;time=2026-12-19T10:00:0{n}.000Z :bob!u@h PRIVMSG #chat :x{n}" for n in range(9)]
        self.run_feed(client, lines)
        self.assertEqual(len(client.batches["h1"]["lines"]), 3)

    def test_floors_are_saved_and_read_back(self):
        import tempfile
        client = self.client()
        with tempfile.TemporaryDirectory() as folder:
            client.history_floor_path = lambda: folder + "/x.json"
            client.history_floor["#chat"] = 12.5
            client.save_history_floors()
            again = self.client()
            again.history_floor_path = client.history_floor_path
            again.load_history_floors()
            self.assertEqual(again.history_floor, {"#chat": 12.5})

    def test_live_lines_move_the_floor_and_the_ceiling(self):
        client = self.client()
        client.note_msgid("#chat", irctokens.tokenise("@msgid=a;time=2026-12-19T10:00:05.000Z :bob!u@h PRIVMSG #chat :x"))
        client.note_msgid("#chat", irctokens.tokenise("@msgid=b;time=2026-12-19T10:00:09.000Z :bob!u@h PRIVMSG #chat :y"))
        self.assertGreater(client.history_floor["#chat"], client.history_ceiling["#chat"])



@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class HistoryCommands(HistoryCase, unittest.TestCase):
    def args(self, text):
        return text.split()

    def command(self, client, text):
        asyncio.run(client.cmd_chathistory(self.args(text)))

    def test_scrollback_asks_for_lines_before_the_oldest(self):
        client = self.client()
        client.history_ceiling["#chat"] = 1766145600.0
        asyncio.run(client.cmd_scrollback(["/scrollback", "25"]))
        self.assertEqual(client.sent, ["CHATHISTORY BEFORE #chat timestamp=2025-12-19T12:00:00.000Z 25"])

    def test_scrollback_without_a_ceiling_starts_from_now(self):
        client = self.client()
        asyncio.run(client.cmd_scrollback(["/scrollback"]))
        self.assertTrue(client.sent[0].startswith("CHATHISTORY BEFORE #chat timestamp="))

    def test_scrollback_says_when_the_server_has_no_history(self):
        client = self.client(cap=None)
        asyncio.run(client.cmd_scrollback(["/scrollback"]))
        self.assertEqual(client.sent, [])
        self.assertIn("does not offer chathistory", client.shown[0])

    def test_scrollback_checks_its_argument(self):
        client = self.client()
        asyncio.run(client.cmd_scrollback(["/scrollback", "lots"]))
        self.assertEqual(client.sent, [])
        self.assertIn("Usage", client.shown[0])

    def test_the_subcommands_become_chathistory_lines(self):
        for text, expected in (
                ("/chathistory latest 10", "CHATHISTORY LATEST #chat * 10"),
                ("/chathistory before msgid=abc 5", "CHATHISTORY BEFORE #chat msgid=abc 5"),
                ("/chathistory after 2026-12-19T10:00:00Z", "CHATHISTORY AFTER #chat timestamp=2026-12-19T10:00:00Z 100"),
                ("/chathistory around msgid=abc", "CHATHISTORY AROUND #chat msgid=abc 100"),
                ("/chathistory between msgid=a msgid=b 7", "CHATHISTORY BETWEEN #chat msgid=a msgid=b 7"),
                ("/chathistory targets 2026-12-18T00:00:00Z 2026-12-19T00:00:00Z", "CHATHISTORY TARGETS timestamp=2026-12-18T00:00:00Z timestamp=2026-12-19T00:00:00Z 100")):
            client = self.client()
            self.command(client, text)
            self.assertEqual(client.sent, [expected], text)

    def test_bad_references_get_the_usage(self):
        for text in ("/chathistory", "/chathistory sideways", "/chathistory before", "/chathistory before nonsense", "/chathistory between msgid=a"):
            client = self.client()
            self.command(client, text)
            self.assertEqual(client.sent, [], text)
            self.assertIn("Usage", client.shown[0], text)


if __name__ == "__main__":
    unittest.main()
