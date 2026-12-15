"""Check that a user who is not logged in is never remembered as logged in.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient


def make_client():
    client = base_client()
    client.account_cache = {}
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.friends = type("Friends", (), {"is_friend": lambda self, nick: nick == "bob"})()
    client.who_details = []
    client.who_user_request = False
    client.gui.irc_client = client
    client._who_reply_data_handler = lambda away_status, nickname: None
    return client


def who_reply(client, account):
    """A WHOX reply (354) for bob, with the given account field."""
    asyncio.run(client.bprtcl_who_replies(
        irctokens.tokenise(f":s 354 rude #c user host srv bob H 0 {account} :Real Name")))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class AccountCache(unittest.TestCase):
    def test_a_logged_in_user_is_cached(self):
        client = make_client()
        who_reply(client, "bobacct")
        self.assertEqual(client.account_cache, {"bob": "bobacct"})
        self.assertEqual(client.who_user_data["bob"]["account"], "bobacct")

    def test_whox_zero_means_not_logged_in(self):
        client = make_client()
        who_reply(client, "0")
        self.assertEqual(client.account_cache, {})
        self.assertEqual(client.who_user_data["bob"]["account"], "")

    def test_a_logout_of_a_user_who_was_never_logged_in_says_nothing(self):
        client = make_client()
        who_reply(client, "0")
        client.prtcl_ACCOUNT(irctokens.tokenise(":bob!u@h ACCOUNT *"))
        self.assertEqual(client.shown, [])

    def test_a_logout_of_a_logged_in_friend_is_shown(self):
        client = make_client()
        who_reply(client, "bobacct")
        client.prtcl_ACCOUNT(irctokens.tokenise(":bob!u@h ACCOUNT *"))
        self.assertEqual(client.shown, ["bob logged out of their account\n"])
        self.assertEqual(client.account_cache, {})

    def test_extended_join_star_means_not_logged_in(self):
        client = make_client()
        client.cache_accountname("bob", "*")
        self.assertEqual(client.account_cache, {})

    def test_a_user_who_logs_out_is_forgotten_by_a_later_whox(self):
        client = make_client()
        who_reply(client, "bobacct")
        who_reply(client, "0")
        self.assertEqual(client.account_cache, {})

    def test_an_empty_account_is_not_cached(self):
        client = make_client()
        client.cache_accountname("bob", "")
        self.assertEqual(client.account_cache, {})


if __name__ == "__main__":
    unittest.main()
