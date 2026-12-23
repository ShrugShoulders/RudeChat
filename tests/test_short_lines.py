"""A line with too few parameters is ignored with one warning; well-formed lines are handled as before."""
import asyncio
import logging
import unittest
from types import SimpleNamespace

import irctokens

import test_notice
from test_capabilities import RudeChatClient
from rudechat4.Client import rude_ircutil


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ShortLines(unittest.TestCase):
    def client(self):
        client = test_notice.Notices.client(test_notice.Notices())
        client.sent = []
        client.current_channel = "#a"
        client.is_displayed = lambda: True
        client.pop_out_window = lambda channel: None
        client.monitored = {}
        client.friends = SimpleNamespace(is_friend=lambda n: True, is_online=lambda n: False,
                                         mark_online=lambda n: None, mark_offline=lambda n: None)
        client.gui = SimpleNamespace(channel_topics={}, topic_label=SimpleNamespace(setText=lambda t: None),
                                     popped_out_channels={}, trigger_desktop_notification=lambda **k: None)

        async def send(line):
            client.sent.append(line)
        client.send_message = send
        return client

    def handle(self, client, line):
        tokens = irctokens.tokenise(line)
        handler = {"PRIVMSG": client.prtcl_PRIVMSG, "TOPIC": client.bprtcl_topic, "331": client.bprtcl_topic,
                   "332": client.bprtcl_topic, "333": client.bprtcl_topic, "PING": client.prtcl_PING,
                   "730": client.prtcl_monitor_online, "731": client.prtcl_monitor_offline,
                   "734": client.prtcl_monitor_full}[tokens.command]
        result = handler(tokens)
        if asyncio.iscoroutine(result):
            asyncio.run(result)

    def test_too_few_parameters_are_ignored_and_warned_about_once(self):
        for line in (":bob!u@h PRIVMSG", ":bob!u@h PRIVMSG #a", ":srv TOPIC", ":srv 331", ":srv 331 rude", ":srv 332 rude #a",
                     ":srv 333 rude #a", "PING", ":srv 730", ":srv 731", ":srv 734", ":srv 734 rude"):
            with self.subTest(line=line):
                client = self.client()
                with self.assertLogs(level=logging.WARNING) as logged:
                    self.handle(client, line)
                self.assertEqual(len(logged.records), 1)
                self.assertIn(irctokens.tokenise(line).command, logged.output[0])
                self.assertEqual((client.shown, client.sent), ([], []))

    def test_the_warning_does_not_repeat_the_text_of_the_line(self):
        client = self.client()
        with self.assertLogs(level=logging.WARNING) as logged:
            self.handle(client, ":bob!u@h PRIVMSG secret-target")
        self.assertNotIn("secret-target", logged.output[0])

    def test_a_ping_is_answered(self):
        client = self.client()
        self.handle(client, "PING :abc123")
        self.assertEqual(client.sent, ["PONG abc123"])

    def test_a_ping_token_with_a_space_or_a_leading_colon_is_sent_back_whole(self):
        for line, reply in (("PING :a b", "PONG :a b"), ("PING ::odd", "PONG ::odd"), ("PING :", "PONG :"),
                            ("PING plain", "PONG plain")):
            client = self.client()
            self.handle(client, line)
            self.assertEqual(client.sent, [reply], line)

    def test_a_topic_change_names_the_channel_first(self):
        client = self.client()
        self.handle(client, ":bob!u@h TOPIC #a :New topic")
        self.assertEqual(client.gui.channel_topics["Example"]["#a"], "New topic")

    def test_a_topic_left_off_means_it_was_cleared(self):
        client = self.client()
        self.handle(client, ":bob!u@h TOPIC #a")
        self.assertEqual(client.gui.channel_topics["Example"]["#a"], "")

    def test_the_topic_numerics_name_the_channel_second(self):
        client = self.client()
        self.handle(client, ":srv 332 rude #a :Hello there")
        self.assertEqual(client.gui.channel_topics["Example"]["#a"], "Hello there")
        self.handle(client, ":srv 331 rude #a")
        self.assertEqual(client.gui.channel_topics["Example"]["#a"], "")

    def test_the_monitor_full_notice_reads_its_limit(self):
        client = self.client()
        self.handle(client, ":srv 734 rude 100 bob,alice :Monitor list is full")
        self.assertIn("(100)", client.shown[0])
        self.assertIn("bob,alice", client.shown[0])

    def test_has_params_counts_what_came(self):
        tokens = irctokens.tokenise(":srv NOTICE #a :hi")
        with self.assertNoLogs(level=logging.WARNING):
            self.assertTrue(rude_ircutil.has_params(tokens, 2))
        with self.assertLogs(level=logging.WARNING):
            self.assertFalse(rude_ircutil.has_params(tokens, 3))


if __name__ == "__main__":
    unittest.main()
