"""Check which parameter each mode letter in an incoming MODE line takes. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import irctokens

try:
    from rudechat4.rude_client import RudeChatClient
except ImportError as e:  # PyQt6 or another GUI dependency is missing.
    RudeChatClient = None
    IMPORT_ERROR = e


def make_client():
    client = RudeChatClient.__new__(RudeChatClient)
    client.chantypes = ["#", "&"]
    client.nickname = "rude"
    client.chanmodes = {'list': ['e', 'I', 'b', 'q'], 'parameter': ['k'], 'setting': ['f', 'l', 'j'],
                        'no_parameter': ['i', 'm', 'n', 't']}
    client.mode_to_symbol = {"o": "@", "v": "+"}
    client.mode_values = ["@", "+"]
    client.user_modes = {}
    client.channel_users = {"#c": ["bob", "carol"]}
    client.current_channel = "#other"
    client.logged = []
    client._log_channel_message = lambda channel, message: client.logged.append(message)
    client.sort_users = lambda users, channel: users
    client.update_user_selector_list = lambda channel: None
    return client


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ModeParameters(unittest.TestCase):
    def handle(self, client, line):
        client.prtcl_MODE(irctokens.tokenise(line))

    def test_removing_a_limit_leaves_the_nick_for_the_next_mode(self):
        client = make_client()
        self.handle(client, ":op!u@h MODE #c -l+o bob")
        self.assertEqual(client.user_modes["#c"], {"bob": {"o"}})

    def test_removing_a_limit_does_not_show_a_parameter(self):
        client = make_client()
        self.handle(client, ":op!u@h MODE #c -l+o bob")
        self.assertIn("-l removed for #c by op", client.logged[0])
        self.assertNotIn("bob", client.logged[0])

    def test_setting_a_limit_takes_its_number(self):
        client = make_client()
        self.handle(client, ":op!u@h MODE #c +lo 50 bob")
        self.assertEqual(client.user_modes["#c"], {"bob": {"o"}})
        self.assertIn("+l 50 set for #c by op", client.logged[0])

    def test_removing_a_key_still_takes_its_parameter(self):
        client = make_client()
        self.handle(client, ":op!u@h MODE #c -k+o secret bob")
        self.assertEqual(client.user_modes["#c"], {"bob": {"o"}})

    def test_removing_a_ban_takes_its_mask(self):
        client = make_client()
        self.handle(client, ":op!u@h MODE #c -b+v *!*@bad.host carol")
        self.assertEqual(client.user_modes["#c"], {"carol": {"v"}})

    def test_a_flag_mode_takes_no_parameter(self):
        client = make_client()
        self.handle(client, ":op!u@h MODE #c +m+o bob")
        self.assertEqual(client.user_modes["#c"], {"bob": {"o"}})

    def test_a_user_mode_change_creates_no_channel_entries(self):
        client = make_client()
        self.handle(client, ":rude!u@h MODE rude :+iw")
        self.assertEqual(client.user_modes, {})
        self.assertEqual(list(client.channel_users), ["#c"])
        self.assertEqual(client.logged, [])

    def test_a_user_mode_set_by_the_server_creates_no_channel_entries(self):
        client = make_client()
        self.handle(client, ":zinc.example.net MODE rude +i")
        self.assertEqual(client.user_modes, {})
        self.assertEqual(list(client.channel_users), ["#c"])

    def test_a_channel_mode_on_another_channel_type_still_works(self):
        client = make_client()
        client.channel_users["&local"] = ["bob"]
        self.handle(client, ":op!u@h MODE &local +o bob")
        self.assertEqual(client.user_modes["&local"], {"bob": {"o"}})


if __name__ == "__main__":
    unittest.main()
