"""Check the CTCP reply limit and the size of the server tab. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest
from datetime import datetime

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient
from rudechat4 import __version__


def make_client():
    client = base_client(send_ctcp_response=True)
    client.casemapping = "rfc1459"
    client.message_time = lambda tokens: datetime(2026, 1, 1, 12, 0, 0)
    client.motd_dict = {}
    client.add_server_message = RudeChatClient.add_server_message.__get__(client)
    client.highlight_server = lambda server_activity=False: None
    client.server_name = "Example"
    client.time_zone = "UTC"
    return client


def request(client, nick, command="VERSION"):
    asyncio.run(client.handle_ctcp(irctokens.tokenise(f":{nick}!u@h PRIVMSG rude :\x01{command}\x01")))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class CtcpFlood(unittest.TestCase):
    def test_a_flooder_gets_a_few_replies_then_none(self):
        client = make_client()
        for _ in range(50):
            request(client, "bob")
        self.assertEqual(len(client.sent), client.CTCP_PER_SENDER)

    def test_the_server_tab_does_not_grow_with_each_ignored_request(self):
        client = make_client()
        for _ in range(500):
            request(client, "bob")
        lines = client.motd_dict["Example"].count("\n")
        self.assertLessEqual(lines, client.CTCP_PER_SENDER + 1)  # Each reply, and one note.
        self.assertIn("too many requests from bob", client.motd_dict["Example"])

    def test_other_senders_still_get_replies(self):
        client = make_client()
        for _ in range(20):
            request(client, "bob")
        request(client, "alice")
        self.assertEqual(client.sent[-1], f"NOTICE alice :\x01VERSION RudeChat{__version__}\x01")

    def test_many_senders_together_are_limited_too(self):
        client = make_client()
        for n in range(100):
            request(client, f"nick{n}")
        self.assertEqual(len(client.sent), client.CTCP_IN_ALL)
        self.assertEqual(client.motd_dict["Example"].count("too many requests,"), 1)

    def test_the_limit_is_per_nick_in_any_case(self):
        client = make_client()
        for nick in ["Bob", "bob", "BOB", "bOb", "Bob"]:
            request(client, nick)
        self.assertEqual(len(client.sent), client.CTCP_PER_SENDER)

    def test_replies_resume_after_the_window(self):
        client = make_client()
        for _ in range(client.CTCP_PER_SENDER):
            self.assertTrue(client.ctcp_reply_allowed("bob", now=100.0))
        self.assertFalse(client.ctcp_reply_allowed("bob", now=105.0))
        self.assertTrue(client.ctcp_reply_allowed("bob", now=100.0 + client.CTCP_WINDOW + 1))

    def test_old_senders_are_forgotten(self):
        client = make_client()
        for n in range(200):
            client.ctcp_reply_allowed(f"nick{n}", now=float(n) * 20)
        self.assertLess(len(client.ctcp_replies), 3)

    def test_every_command_counts(self):
        client = make_client()
        for command in ["VERSION", "PING 1", "TIME", "FINGER", "CLIENTINFO", "MOO", "VERSION"]:
            request(client, "bob", command)
        self.assertEqual(len(client.sent), client.CTCP_PER_SENDER)

    def test_actions_are_not_limited(self):
        client = make_client()
        client.handle_action_ctcp = None
        calls = []

        async def action(timestamp, sender, target, content, when=None):
            calls.append(content)
        client.handle_action_ctcp = action
        for _ in range(30):
            asyncio.run(client.handle_ctcp(irctokens.tokenise(":bob!u@h PRIVMSG #x :\x01ACTION waves\x01")))
        self.assertEqual(len(calls), 30)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ServerTabSize(unittest.TestCase):
    def test_the_tab_keeps_only_the_newest_text(self):
        client = make_client()
        client.SERVER_TAB_LIMIT = 1000
        for n in range(500):
            client.add_server_message(f"line {n}\n")
        tab = client.motd_dict["Example"]
        self.assertLessEqual(len(tab), 1000)
        self.assertTrue(tab.endswith("line 499\n"))
        self.assertTrue(tab.startswith("line "))  # Not part-way through a line.

    def test_a_short_tab_is_kept_whole(self):
        client = make_client()
        client.add_server_message("one\n")
        client.add_server_message("two\n")
        self.assertEqual(client.motd_dict["Example"], "one\ntwo\n")


if __name__ == "__main__":
    unittest.main()
