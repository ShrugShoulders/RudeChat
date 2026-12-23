"""A channel joined with /join is saved to the server's auto_join_channels. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

from rudechat4.Util import config_store
from settings_helper import save, temporary_settings
from test_join_channel import make_client

ENTRY = "[IRC]\nserver_name = Home\nserver = irc.example.net\nport = 6697\nnickname = bob\nauto_join_channels = {}\n"


class RememberChannel(unittest.TestCase):
    def setUp(self):
        temporary_settings(self)

    def join(self, listed="#a", channel="#b", key=None, znc=False, confirmed=True):
        save("Home", ENTRY.format(listed))
        client = make_client()
        client.config, client.znc_connection = "Home", znc
        client.auto_join_channels = [listed] if listed else []

        async def run():
            await client.join_channel(channel, key)
            client.remember_channel(channel, key)
            if confirmed:
                client.confirm_join_key(channel)  # What our own JOIN does
        asyncio.run(run())
        return client

    def saved(self):
        return config_store.read_server_settings("Home").get("IRC", "auto_join_channels")

    def test_new_channel_is_added_to_the_list(self):
        client = self.join()
        self.assertEqual(self.saved(), "#a,#b")
        self.assertEqual(client.auto_join_channels, ["#a", "#b"])

    def test_key_is_saved_with_the_channel(self):
        self.join(key="hunter2")
        self.assertEqual(self.saved(), "#a,#b hunter2")

    def test_listed_channel_is_not_added_twice(self):
        self.join(listed="#Ab", channel="#ab")
        self.assertEqual(self.saved(), "#Ab")

    def test_empty_list_gets_the_channel(self):
        self.join(listed="")
        self.assertEqual(self.saved(), "#b")

    def test_zNC_keeps_its_own_channels(self):
        self.join(znc=True)
        self.assertEqual(self.saved(), "#a")

    def test_a_join_the_server_has_not_confirmed_is_not_saved(self):
        client = self.join(confirmed=False)
        self.assertEqual(self.saved(), "#a")
        self.assertEqual(client.save_on_join["#b"], ("#b", None))  # Waiting for the server

    def test_a_refused_join_is_never_saved(self):
        client = self.join(confirmed=False)
        client.m_prtcl_ChannelJoinUnable(irctokens.tokenise(":irc 473 rude #b :Cannot join channel (+i)"))
        client.confirm_join_key("#b")  # Even if a later join of it succeeds without /join
        self.assertEqual(self.saved(), "#a")

    def test_failed_join_saves_nothing(self):
        self.join(channel="bad name")
        self.assertEqual(self.saved(), "#a")


class ForgetChannel(unittest.TestCase):
    def setUp(self):
        temporary_settings(self)

    def saved(self):
        return config_store.read_server_settings("Home").get("IRC", "auto_join_channels")

    def part(self, listed, channel, znc=False):
        save("Home", ENTRY.format(listed))
        client = make_client()
        client.config, client.znc_connection = "Home", znc
        client.auto_join_channels = listed.split(",")
        client.joined_channels = [channel]
        client.forget_saved_channel(channel)
        return client

    def test_parting_takes_the_channel_off_the_list(self):
        client = self.part("#a,#b hunter2,#c", "#B")
        self.assertEqual(self.saved(), "#a,#c")
        self.assertEqual(client.auto_join_channels, ["#a", "#c"])

    def test_a_channel_not_listed_changes_nothing(self):
        self.part("#a", "#b")
        self.assertEqual(self.saved(), "#a")

    def test_zNC_keeps_its_own_channels_on_part(self):
        self.part("#a", "#a", znc=True)
        self.assertEqual(self.saved(), "#a")

    def test_a_private_chat_is_not_a_channel(self):
        self.part("#a", "alice")
        self.assertEqual(self.saved(), "#a")


if __name__ == "__main__":
    unittest.main()
