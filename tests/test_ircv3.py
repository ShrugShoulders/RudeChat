"""The pure IRCv3 helpers: tags, labels, sts policies, chathistory lines and typing."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from rudechat4.Client import rude_ircv3 as v


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Tags(unittest.TestCase):
    def test_values_are_escaped(self):
        self.assertEqual(v.escape_tag_value("a;b c\\d\r\n"), "a\\:b\\sc\\\\d\\r\\n")

    def test_a_prefix_has_a_trailing_space_and_bare_keys(self):
        self.assertEqual(v.tag_prefix({"label": "rc1", "+draft/react": "👍", "+typing": ""}), "@label=rc1;+draft/react=👍;+typing ")

    def test_no_tags_no_prefix(self):
        self.assertEqual(v.tag_prefix({}), "")
        self.assertEqual(v.tag_prefix(None), "")

    def test_a_tag_value_survives_a_round_trip_through_irctokens(self):
        import irctokens
        line = v.tag_prefix({"+draft/reply": "a b;c\\d"}) + "TAGMSG #x"
        self.assertEqual(irctokens.tokenise(line).tags["+draft/reply"], "a b;c\\d")

    def test_cap_values_are_split(self):
        self.assertEqual(v.parse_cap_value("port=6697,preload,duration=5"), {"port": "6697", "preload": "", "duration": "5"})
        self.assertEqual(v.parse_cap_value(""), {})

    def test_clienttagdeny(self):
        self.assertTrue(v.client_tag_allowed(None, "typing"))
        self.assertTrue(v.client_tag_allowed("", "typing"))
        self.assertFalse(v.client_tag_allowed("*", "typing"))
        self.assertFalse(v.client_tag_allowed("typing,draft/react", "typing"))
        self.assertTrue(v.client_tag_allowed("typing", "draft/react"))
        self.assertTrue(v.client_tag_allowed("*,-typing", "typing"))
        self.assertFalse(v.client_tag_allowed("*,-typing", "draft/react"))


class LabelTable(unittest.TestCase):
    def test_labels_are_short_and_unique(self):
        labels = v.Labels()
        first, second = labels.new("JOIN #a"), labels.new("JOIN #b")
        self.assertNotEqual(first, second)
        self.assertLess(len(first), 16)

    def test_a_label_gives_back_its_command_once(self):
        labels = v.Labels()
        label = labels.new("WHOIS bob", target="bob")
        self.assertEqual(labels.get(label)["command"], "WHOIS bob")
        self.assertEqual(labels.done(label)["target"], "bob")
        self.assertIsNone(labels.done(label))
        self.assertIsNone(labels.get("rcnope"))

    def test_old_labels_expire(self):
        clock = Clock()
        labels = v.Labels(clock)
        label = labels.new("PING x")
        clock.now += labels.TIMEOUT + 1
        self.assertIsNone(labels.get(label))

    def test_the_table_does_not_grow_without_end(self):
        labels = v.Labels()
        for number in range(labels.MAX_PENDING + 50):
            labels.new(f"PING {number}")
        self.assertEqual(len(labels.pending), labels.MAX_PENDING)


class Sts(unittest.TestCase):
    def test_a_policy_is_read(self):
        self.assertEqual(v.parse_sts("port=6697,duration=2592000,preload"), {"port": 6697, "duration": 2592000, "preload": True})
        self.assertEqual(v.parse_sts("duration=0"), {"port": None, "duration": 0, "preload": False})

    def test_bad_values_are_dropped(self):
        self.assertEqual(v.parse_sts("port=0,duration=-5"), {"port": None, "duration": None, "preload": False})
        self.assertEqual(v.parse_sts("port=70000,duration=x"), {"port": None, "duration": None, "preload": False})
        self.assertEqual(v.parse_sts(None), {"port": None, "duration": None, "preload": False})

    def store(self, clock=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "sts.json")
        return v.StsStore(path, clock or Clock(5000.0)), path

    def test_a_policy_is_kept_until_it_ends(self):
        clock = Clock()
        store, _ = self.store(clock)
        store.remember("Irc.Example.NET.", 6697, 100)
        self.assertEqual(store.policy("irc.example.net")["port"], 6697)
        clock.now += 101
        self.assertIsNone(store.policy("irc.example.net"))

    def test_a_duration_of_zero_removes_it(self):
        store, _ = self.store()
        store.remember("h", 6697, 100)
        self.assertTrue(store.remember("h", 6697, 0))
        self.assertIsNone(store.policy("h"))
        self.assertFalse(store.forget("h"))

    def test_policies_are_saved_and_read_back(self):
        store, path = self.store()
        store.remember("h", 6697, 100)
        again = v.StsStore(path, store.clock)
        self.assertEqual(again.policy("h")["port"], 6697)
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o077, 0)

    def test_a_damaged_file_is_ignored(self):
        store, path = self.store()
        with open(path, "w") as f:
            f.write("{not json")
        self.assertEqual(v.StsStore(path).policies, {})
        with open(path, "w") as f:
            json.dump({"a": {"port": "x", "expires": 1}, "b": 5, "c": {"port": 6697, "expires": 9e9}}, f)
        self.assertEqual(list(v.StsStore(path).policies), ["c"])


class ChatHistoryLines(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(v.chathistory_line("latest", "#a", "*", limit=50), "CHATHISTORY LATEST #a * 50")
        self.assertEqual(v.chathistory_line("BEFORE", "#a", "msgid=abc", limit=10), "CHATHISTORY BEFORE #a msgid=abc 10")
        self.assertEqual(v.chathistory_line("between", "#a", "msgid=a", "msgid=b", limit=5), "CHATHISTORY BETWEEN #a msgid=a msgid=b 5")
        self.assertEqual(v.chathistory_line("targets", None, "timestamp=1", "timestamp=2", limit=9), "CHATHISTORY TARGETS timestamp=1 timestamp=2 9")

    def test_timestamps_are_utc_with_milliseconds(self):
        when = datetime(2026, 12, 19, 12, 30, 5, 123456, tzinfo=timezone.utc)
        self.assertEqual(v.timestamp_ref(when), "timestamp=2026-12-19T12:30:05.123Z")
        self.assertEqual(v.timestamp_ref(0), "timestamp=1970-01-01T00:00:00.000Z")

    def test_references_are_checked(self):
        for good in ("*", "msgid=abc123", "timestamp=2026-12-19T12:30:05.123Z", "timestamp=2026-12-19T12:30:05Z"):
            self.assertTrue(v.valid_msgref(good), good)
        for bad in ("", "abc", "msgid=", "timestamp=yesterday", None):
            self.assertFalse(v.valid_msgref(bad), bad)


class TypingSending(unittest.TestCase):
    def sender(self):
        self.clock = Clock()
        return v.TypingSender(self.clock)

    def test_typing_starts_with_active(self):
        s = self.sender()
        self.assertEqual(s.text_changed("#a", "h"), [("#a", "active")])

    def test_active_is_not_repeated_within_three_seconds(self):
        s = self.sender()
        s.text_changed("#a", "h")
        self.clock.now += 1
        self.assertEqual(s.text_changed("#a", "he"), [])
        self.clock.now += 2.5
        self.assertEqual(s.text_changed("#a", "hel"), [("#a", "active")])

    def test_a_pause_with_text_left_is_paused(self):
        s = self.sender()
        s.text_changed("#a", "h")
        self.clock.now += 4
        self.assertEqual(s.tick(), [])
        self.clock.now += 1.5
        self.assertEqual(s.tick(), [("#a", "paused")])
        self.assertEqual(s.tick(), [])   # Said once

    def test_typing_again_after_a_pause_is_active_again(self):
        s = self.sender()
        s.text_changed("#a", "h")
        self.clock.now += 6
        s.tick()
        self.assertEqual(s.text_changed("#a", "he"), [("#a", "active")])

    def test_clearing_the_box_is_done(self):
        s = self.sender()
        s.text_changed("#a", "h")
        self.assertEqual(s.text_changed("#a", ""), [("#a", "done")])
        self.assertEqual(s.text_changed("#a", ""), [])

    def test_sending_the_message_needs_no_done(self):
        s = self.sender()
        s.text_changed("#a", "hello")
        s.message_sent()
        self.assertEqual(s.text_changed("#a", ""), [])

    def test_a_command_is_not_typing(self):
        s = self.sender()
        self.assertEqual(s.text_changed("#a", "/join #b"), [])
        self.assertEqual(s.text_changed("#a", "//not a command"), [("#a", "active")])

    def test_changing_tab_ends_the_old_one(self):
        s = self.sender()
        s.text_changed("#a", "hello")
        self.assertEqual(s.text_changed("#b", "hello"), [("#a", "done"), ("#b", "active")])

    def test_no_target_means_no_typing(self):
        s = self.sender()
        s.text_changed("#a", "hello")
        self.assertEqual(s.text_changed("", "hello"), [("#a", "done")])


class TypingReceiving(unittest.TestCase):
    def board(self):
        self.clock = Clock()
        return v.TypingBoard(self.clock)

    def test_active_ends_after_six_seconds(self):
        b = self.board()
        self.assertTrue(b.update("#a", "bob", "active"))
        self.assertEqual(b.names("#a"), ["bob"])
        self.clock.now += 6.1
        self.assertEqual(b.names("#a"), [])

    def test_paused_lasts_thirty_seconds(self):
        b = self.board()
        b.update("#a", "bob", "paused")
        self.clock.now += 29
        self.assertEqual(b.names("#a"), ["bob"])
        self.clock.now += 2
        self.assertEqual(b.names("#a"), [])

    def test_done_and_a_message_clear_the_name(self):
        b = self.board()
        b.update("#a", "bob", "active")
        self.assertTrue(b.update("#a", "bob", "done"))
        b.update("#a", "amy", "active")
        self.assertTrue(b.clear("#a", "amy"))
        self.assertEqual(b.names("#a"), [])

    def test_a_repeat_changes_nothing(self):
        b = self.board()
        b.update("#a", "bob", "active")
        self.assertFalse(b.update("#a", "bob", "active"))

    def test_text(self):
        self.assertEqual(v.typing_text([]), "")
        self.assertEqual(v.typing_text(["bob"]), "bob is typing…")
        self.assertEqual(v.typing_text(["bob", "amy"]), "bob and amy are typing…")
        self.assertEqual(v.typing_text(["a", "b", "c"]), "a, b and c are typing…")
        self.assertEqual(v.typing_text(list("abcd")), "Several people are typing…")


if __name__ == "__main__":
    unittest.main()
