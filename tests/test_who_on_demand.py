"""WHO is sent for channels when they are looked at, and for one user when User Info asks."""
import asyncio
import types
import unittest

try:
    from rudechat4.rude_client import RudeChatClient
except ImportError:  # GUI dependencies are missing
    RudeChatClient = None


def make_client():
    client = RudeChatClient.__new__(RudeChatClient)
    client.server_name = "Net"
    client.chantypes = "#&"
    client.casefold = str.lower
    client.joined_channels = ["#a", "#b", "#c"]
    client.current_channel = "#a"
    client.cap_who_for_chan = []
    client.gui = types.SimpleNamespace(pop_out_windows={}, highlight_away_users=lambda: None)
    client.is_displayed = lambda: True
    return client


@unittest.skipIf(RudeChatClient is None, "PyQt6 is not available")
class ViewedChannels(unittest.TestCase):
    def test_only_what_is_on_screen_is_asked_about(self):
        client = make_client()
        client.gui.pop_out_windows = {("Net", "#C"): None, ("Other", "#b"): None, ("Net", "amy"): None}
        self.assertEqual(client.channels_awaiting_who(), ["#a", "#c"])
        client.cap_who_for_chan = ["#a", "#c"]
        self.assertEqual(client.channels_awaiting_who(), [])

    def test_a_server_that_is_not_on_screen_has_no_chat_view(self):
        client = make_client()
        client.is_displayed = lambda: False
        self.assertEqual(client.channels_awaiting_who(), [])

    def test_a_private_chat_or_a_left_channel_is_not_asked_about(self):
        client = make_client()
        for name in ("amy", "#gone", None):
            client.current_channel = name
            self.assertEqual(client.channels_awaiting_who(), [], name)


@unittest.skipIf(RudeChatClient is None, "PyQt6 is not available")
class UserLookup(unittest.TestCase):
    def test_shared_channels_and_real_name_come_without_asking(self):
        client = make_client()
        client.mode_values = {"@": "o"}
        client.channel_users = {"#a": ["@amy"], "#b": ["amy"]}
        client.who_user_data, client.account_cache = {}, {}
        client.user_hostmasks = {"amy": ("u", "h")}
        client.user_realnames = {"amy": "Amy A"}
        details = client.user_details("amy")
        self.assertEqual((details["shared-channels"], details["who_message"]), ("#a, #b", "Amy A"))
        client.who_user_data = {"amy": {"nickname": "amy", "shared-channels": "#b", "server": "s"}}
        self.assertEqual(client.user_details("amy")["shared-channels"], "#a, #b")

    def test_lookup_sends_one_who_and_waits_for_the_answer(self):
        client = make_client()
        client.who_user_data = {}
        sent = []

        async def send_who(nick):
            sent.append(nick)
            client.who_user_data[nick] = {}
        client.send_who = send_who
        self.assertTrue(asyncio.run(client.lookup_user("amy")))
        self.assertEqual(sent, ["amy"])


if __name__ == "__main__":
    unittest.main()
