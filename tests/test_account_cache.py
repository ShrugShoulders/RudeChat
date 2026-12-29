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


def account_message(client, line):
    client.prtcl_ACCOUNT(irctokens.tokenise(line))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class UserDataAccount(unittest.TestCase):
    """The User Data window reads who_user_data. It must follow ACCOUNT, extended-join, NICK and QUIT."""
    def client(self, account="oldacct"):
        client = make_client()
        client.mode_values = ["@", "+"]
        client.user_hostmasks = {}
        client.user_realnames = {}
        client.channel_users = {}
        client.parse_prefix = lambda prefix: tuple(prefix.split("!", 1)) if "!" in prefix else (prefix, "")
        who_reply(client, account)
        return client

    def shown_account(self, client, nick="bob"):
        return client.user_details(nick).get("account")

    def test_a_login_updates_the_window(self):
        client = self.client("0")
        account_message(client, ":bob!u@h ACCOUNT newacct")
        self.assertEqual(self.shown_account(client), "newacct")

    def test_a_logout_updates_the_window(self):
        client = self.client()
        account_message(client, ":bob!u@h ACCOUNT *")
        self.assertEqual(self.shown_account(client), "")

    def test_a_change_to_another_account_updates_the_window(self):
        client = self.client()
        account_message(client, ":bob!u@h ACCOUNT other")
        self.assertEqual(self.shown_account(client), "other")
        self.assertEqual(client.account_cache, {"bob": "other"})

    def test_a_user_who_was_never_asked_about_gets_no_entry_made_up(self):
        client = make_client()
        account_message(client, ":bob!u@h ACCOUNT acct")
        self.assertEqual(client.who_user_data, {})
        self.assertEqual(client.account_cache, {"bob": "acct"})

    def test_a_user_known_only_by_hostmask_shows_the_cached_account(self):
        client = make_client()
        client.mode_values = ["@", "+"]
        client.channel_users = {}
        client.user_hostmasks = {"bob": ("u", "h")}
        client.user_realnames = {}
        account_message(client, ":bob!u@h ACCOUNT acct")
        self.assertEqual(client.user_details("bob")["account"], "acct")

    def test_extended_join_updates_the_window(self):
        client = self.client("0")
        client.cache_accountname("bob", "joinacct")
        self.assertEqual(self.shown_account(client), "joinacct")
        client.cache_accountname("bob", "*")
        self.assertEqual(self.shown_account(client), "")

    def test_a_nick_change_keeps_the_account_with_the_person(self):
        client = self.client()
        client.nickname = "rude"
        client.channel_users = {}
        client.dm_list = []
        client.joined_channels = []
        client.user_modes = {}
        client.update_nickname_colors = lambda data, NICK=False: None
        client.prtcl_NICK_dm_helper = lambda *args: None
        asyncio.run(client.prtcl_NICK(irctokens.tokenise(":bob!u@h NICK bobby")))
        self.assertEqual(client.account_cache, {"bobby": "oldacct"})
        self.assertEqual(client.who_user_data["bobby"]["account"], "oldacct")

    def test_a_quit_forgets_the_account(self):
        client = self.client()
        client.channel_users = {}
        client.user_modes = {}
        client.away_users_dict = {}
        client.show_full_hostmask = False
        client.show_join_part_quit_nick = False
        client.friends = type("Friends", (), {"is_friend": lambda self, nick: False,
                                              "mark_offline": lambda self, nick: None})()
        client.prtcl_QUIT(irctokens.tokenise(":bob!u@h QUIT :bye"))
        self.assertEqual(client.account_cache, {})
        self.assertNotIn("bob", client.who_user_data)

    def test_a_reconnect_forgets_every_account(self):
        client = self.client()
        client.is_displayed = lambda: False
        for name in ("motd_dict", "joined_channels", "motd_lines", "channel_users", "user_modes", "names_pending",
                     "pending_join_keys", "mode_to_symbol", "whois_data", "whois_executed", "whois_requested", "cap_who_for_chan",
                     "away_users_dict", "switch_on_join"):
            setattr(client, name, {} if name in ("motd_dict", "channel_users", "user_modes", "pending_join_keys",
                                                 "mode_to_symbol", "whois_data", "away_users_dict") else
                    (set() if name in ("names_pending", "whois_executed", "whois_requested", "switch_on_join") else []))
        client.chantypes = ["#"]
        client.current_channel = ""
        client.reselect_after_reconnect = None
        client.tasks = {}
        client.reset_state()
        self.assertEqual(client.account_cache, {})
        self.assertEqual(client.who_user_data, {})

    def test_an_account_message_with_zero_counts_as_a_logout(self):
        client = self.client()
        account_message(client, ":bob!u@h ACCOUNT 0")
        self.assertEqual(self.shown_account(client), "")
        self.assertEqual(client.account_cache, {})


if __name__ == "__main__":
    unittest.main()
