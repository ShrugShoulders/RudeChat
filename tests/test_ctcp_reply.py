"""Check that a CTCP reply (a NOTICE wrapped in \\x01) is shown cleanly and /ping <nick> is timed. No network, no GUI.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest
from unittest import mock

import irctokens

import test_notice
from test_capabilities import RudeChatClient
from test_notice import plain


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class CtcpReply(unittest.TestCase):
    client = test_notice.Notices.client  # The same stubbed client the notice tests use.

    def reply(self, client, text, source="bob!u@h"):
        return client.prtcl_NOTICE(irctokens.tokenise(f":{source} NOTICE rude :{text}"))

    def ping(self, client, user, at=1000.0):
        with mock.patch("time.time", return_value=at):
            asyncio.run(client.ping_user(user))
        return client.sent[-1]

    def test_no_control_characters_are_shown(self):
        client = self.client()
        self.reply(client, "\x01VERSION RudeChat 4\x01")
        self.assertFalse(any("\x01" in text for text in client.shown + client.server_lines))
        self.assertEqual(client.shown, ["CTCP VERSION reply from bob: RudeChat 4\n"])
        self.assertEqual(client.server_lines, ["CTCP VERSION reply from bob: RudeChat 4\n"])

    def test_a_reply_with_no_text_is_still_readable(self):
        client = self.client()
        self.reply(client, "\x01CLIENTINFO\x01")
        self.assertEqual(client.shown, ["CTCP CLIENTINFO reply from bob\n"])

    def test_a_reply_without_the_closing_character_is_handled(self):
        client = self.client()
        self.reply(client, "\x01TIME noon")
        self.assertEqual(client.shown, ["CTCP TIME reply from bob: noon\n"])

    def test_the_command_is_shown_in_capitals(self):
        client = self.client()
        self.reply(client, "\x01version x\x01")
        self.assertIn("CTCP VERSION reply", client.shown[0])

    def test_a_plain_notice_is_unchanged(self):
        client = self.client()
        self.reply(client, "hello")
        self.assertEqual(plain(client.shown[0]), "-bob- hello\n")

    def test_notices_follow_each_other_with_no_blank_line_between(self):
        client = self.client()
        self.reply(client, "one")
        self.reply(client, "two")
        self.assertEqual([plain(line) for line in client.shown], ["-bob- one\n", "-bob- two\n"])

    def test_an_ignored_sender_shows_nothing(self):
        client = self.client()
        client.ignore_list = ["*!u@h"]
        self.reply(client, "\x01VERSION x\x01")
        self.assertEqual(client.shown, [])

    def test_ping_sends_a_token_and_leaves_the_server_ping_time_alone(self):
        client = self.client()
        client.ping_start_time = 5.0
        line = self.ping(client, "bob")
        self.assertEqual(line, "PRIVMSG bob :\x01PING 1000.000\x01")
        self.assertEqual(client.ping_start_time, 5.0)

    def test_the_reply_reports_the_round_trip_time(self):
        client = self.client()
        self.ping(client, "bob", at=1000.0)
        with mock.patch("time.time", return_value=1000.25):
            self.reply(client, "\x01PING 1000.000\x01")
        self.assertEqual(client.shown, ["Ping reply from bob: 250ms\n"])
        self.assertEqual(client.ctcp_pings, {})

    def test_the_nick_is_matched_in_any_case(self):
        client = self.client()
        self.ping(client, "Bob", at=1000.0)
        with mock.patch("time.time", return_value=1000.1):
            self.reply(client, "\x01PING 1000.000\x01", source="BOB!u@h")
        self.assertIn("Ping reply from BOB: 100ms", client.shown[0])

    def test_a_reply_with_the_wrong_token_is_not_timed(self):
        client = self.client()
        self.ping(client, "bob")
        self.reply(client, "\x01PING 999\x01")
        self.assertEqual(client.shown, ["CTCP PING reply from bob: 999\n"])
        self.assertIn("bob", client.ctcp_pings)

    def test_an_unasked_ping_reply_is_shown_as_text(self):
        client = self.client()
        self.reply(client, "\x01PING 5\x01")
        self.assertEqual(client.shown, ["CTCP PING reply from bob: 5\n"])

    def test_the_server_pong_after_a_user_ping_shows_its_own_time(self):
        client = self.client()
        pings = []
        client.gui.update_server_ping = lambda name, text: pings.append(text)
        client.znc_connection = False
        client.ping_start_time, client.ping_token = 100.0, "rc1"
        self.ping(client, "bob", at=1000.0)
        with mock.patch("time.monotonic", return_value=100.5):
            client.prtcl_PONG(irctokens.tokenise(":irc.example.net PONG irc.example.net :rc1"))
        self.assertEqual(pings, ["500ms"])

    def test_only_the_reply_to_the_latest_ping_stops_the_clock(self):
        client = self.client()
        pings, sent = [], []
        client.gui.update_server_ping = lambda name, text: pings.append(text)
        client.znc_connection = False

        async def send(line):
            sent.append(line)
        client.send_message = send
        for at in (100.0, 101.0):
            with mock.patch("time.monotonic", return_value=at), mock.patch("time.monotonic_ns", return_value=int(at)):
                asyncio.run(client.ping_server())
        self.assertEqual(sent, ["PING rc100", "PING rc101"])
        with mock.patch("time.monotonic", return_value=101.25):
            for token in ("rc100", "irc.example.net", "rc101", "rc101"):
                client.prtcl_PONG(irctokens.tokenise(f":irc.example.net PONG irc.example.net :{token}"))
        self.assertEqual(pings, ["250ms"])

    def test_old_pings_are_forgotten(self):
        client = self.client()
        self.ping(client, "bob", at=1000.0)
        self.ping(client, "carol", at=2000.0)
        self.assertEqual(list(client.ctcp_pings), ["carol"])


if __name__ == "__main__":
    unittest.main()
