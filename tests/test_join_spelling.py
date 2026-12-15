"""A server may answer /join #foo with JOIN #Foo. Everything must end up under the server's spelling."""
import types
import unittest

import irctokens

from test_capabilities import make_client as base_client


def make_client():
    client = base_client()
    client.server = "irc.example.net"
    client.server_name = "Example"
    client.nickname = "me"
    client.joined_channels = ["#foo", "bob"]
    client.cap_who_for_chan = ["#foo"]
    client.detached_channels = []
    client.channel_messages = {"irc.example.net": {"#foo": ["old\n"], "bob": []}}
    client.channel_users = {}
    client.user_modes = {}
    client.mentions = {"#foo": ["m"]}
    client.highlighted_channels = {"Example": {"#foo": {"index": 1}}}
    client.current_channel = "#foo"
    client.redraws = []
    client.friends = types.SimpleNamespace(friend_online=lambda *a: None, is_online=lambda n: False)
    client._mention_nick_cache = {}
    client.pending_join_keys = {}
    client.channel_keys = {}
    client.znc_connection = False
    client.gui.schedule_nickname_colors_save = lambda **k: None
    client.update_gui_channel_list = lambda: client.redraws.append(1)
    client.gui.channel_topics = {"Example": {"#foo": "old topic"}}
    client.gui.renames = []
    client.gui.rename_pop_out = lambda server, old, new: client.gui.renames.append((server, old, new))
    return client


def own_join(client, channel):
    tokens = irctokens.tokenise(f":me!u@h JOIN {channel}")
    client.prtcl_JOIN(tokens)


class Spelling(unittest.TestCase):
    def test_server_spelling_replaces_the_typed_one(self):
        client = make_client()
        own_join(client, "#Foo")
        self.assertEqual(client.joined_channels, ["#Foo", "bob"])
        self.assertEqual(client.cap_who_for_chan, ["#Foo"])
        self.assertEqual(client.current_channel, "#Foo")
        self.assertEqual(client.channel_messages["irc.example.net"]["#Foo"], ["old\n"])
        self.assertNotIn("#foo", client.channel_messages["irc.example.net"])
        self.assertEqual(client.mentions, {"#Foo": ["m"]})
        self.assertEqual(client.highlighted_channels["Example"], {"#Foo": {"index": 1}})
        self.assertEqual(client.gui.channel_topics["Example"], {"#Foo": "old topic"})
        self.assertEqual(client.gui.renames, [("Example", "#foo", "#Foo")])
        self.assertTrue(client.redraws)

    def test_same_spelling_changes_nothing(self):
        client = make_client()
        own_join(client, "#foo")
        self.assertEqual(client.joined_channels, ["#foo", "bob"])
        self.assertEqual(client.gui.renames, [])
        self.assertEqual(client.redraws, [])

    def test_users_stored_under_the_typed_name_move(self):
        client = make_client()
        client.channel_users = {"#foo": ["a"]}
        own_join(client, "#Foo")
        self.assertEqual(client.channel_users, {"#Foo": ["a"]})

    def test_both_spellings_present_are_merged(self):
        client = make_client()
        client.channel_messages["irc.example.net"]["#Foo"] = ["new\n"]
        own_join(client, "#Foo")
        self.assertEqual(client.channel_messages["irc.example.net"]["#Foo"], ["old\n", "new\n"])

    def test_a_channel_we_do_not_track_is_left_alone(self):
        client = make_client()
        own_join(client, "#other")
        self.assertEqual(client.joined_channels, ["#foo", "bob"])

    def test_a_dm_is_not_renamed(self):
        client = make_client()
        client.joined_channels = ["Bob"]
        self.assertFalse(client.adopt_channel_spelling("bob"))
        self.assertEqual(client.joined_channels, ["Bob"])

    def test_casemapping_is_used(self):
        client = make_client()
        client.casemapping = "rfc1459"
        client.joined_channels = ["#a[b"]
        client.channel_messages["irc.example.net"] = {"#a[b": []}
        self.assertTrue(client.adopt_channel_spelling("#A{B"))
        self.assertEqual(client.joined_channels, ["#A{B"])


if __name__ == "__main__":
    unittest.main()
