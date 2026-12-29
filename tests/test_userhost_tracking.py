"""Check that what is known about a nick's username and host follows the person, not the nick.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient

WHO_A = {"nickname": "alice", "username": "a_user", "host": "a.host", "shared-channels": "#x", "mode": ""}


def make_client():
    client = base_client()
    client.server = "irc.example.net"
    client.casemapping = "rfc1459"
    client.channel_messages = {}
    client.away_users_dict = {}
    client.dm_list = []
    client.current_channel = "#other"
    client.show_full_hostmask = False
    client.show_join_part_quit_nick = False
    client.ansi_color_nickname = lambda nick: nick
    client.update_nickname_colors = lambda data, NICK=False: None
    client.prtcl_NICK_dm_helper = lambda new, old: None
    client.update_user_selector_list = lambda channel: None
    client.friends = type("Friends", (), {"mark_offline": lambda self, nick: None})()
    client.gui.popped_out_channels = {}
    client.who_user_data = {"alice": dict(WHO_A)}
    client.user_hostmasks = {"alice": ("a_user", "a.host")}
    client.user_realnames = {}
    return client


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class UserhostFollowsThePerson(unittest.TestCase):
    def test_after_a_quit_the_nick_is_unknown(self):
        client = make_client()
        client.prtcl_QUIT(irctokens.tokenise(":alice!a_user@a.host QUIT :bye"))
        self.assertIsNone(client.known_userhost("alice"))
        self.assertIsNone(client.user_details("alice"))

    def test_a_new_user_of_a_quit_nick_gets_their_own_userhost(self):
        client = make_client()
        client.prtcl_QUIT(irctokens.tokenise(":alice!a_user@a.host QUIT :bye"))
        client.note_hostmask("alice", "b_user", "b.host")
        self.assertEqual(client.known_userhost("alice"), ("b_user", "b.host"))

    def test_a_nick_change_moves_the_who_data(self):
        client = make_client()
        asyncio.run(client.prtcl_NICK(irctokens.tokenise(":alice!a_user@a.host NICK alicia")))
        self.assertEqual(client.known_userhost("alicia"), ("a_user", "a.host"))
        self.assertEqual(client.who_user_data["alicia"]["nickname"], "alicia")

    def test_the_old_nick_is_free_after_a_nick_change(self):
        client = make_client()
        asyncio.run(client.prtcl_NICK(irctokens.tokenise(":alice!a_user@a.host NICK alicia")))
        self.assertIsNone(client.known_userhost("alice"))
        client.note_hostmask("alice", "b_user", "b.host")
        self.assertEqual(client.known_userhost("alice"), ("b_user", "b.host"))


if __name__ == "__main__":
    unittest.main()
