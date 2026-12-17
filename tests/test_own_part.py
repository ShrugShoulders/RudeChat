"""The channel list follows our own PART and JOIN, whichever client on a bouncer sent them."""
import types
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class OwnPartAndJoin(unittest.TestCase):
    def client(self, channels):
        client = make_client(server_name="Net", server="irc.example", nickname="connor",
                             joined_channels=list(channels), current_channel="#a")
        client.gui = mock.Mock(popped_out_channels={"Net": []}, channel_topics={})
        client.channel_messages = {}
        client.highlighted_channels, client.mentions, client.cap_who_for_chan = {}, {}, []
        client.channel_users, client.user_modes, client.pending_join_keys = {}, {}, {}
        client.show_join_part_quit_nick, client.show_full_hostmask = False, True
        client.friends = mock.Mock(**{"friend_online.return_value": None})
        client.update_gui_channel_list = client.keep_view_after_closing = lambda *args: None
        client.note_hostmask = client.update_nickname_colors = lambda *args, **kwargs: None
        client.ansi_color_nickname = str
        client.extended_join = client.znc_connection = False
        client.pending_parts = []
        return client

    def tokens(self, channel):
        mask = types.SimpleNamespace(nickname="connor", username="c", hostname="h")
        return types.SimpleNamespace(hostmask=mask, params=[channel], tags={})

    def test_a_part_we_did_not_ask_for_drops_the_channel(self):
        client = self.client(["#a", "#B"])
        client.prtcl_PART(self.tokens("#b"))
        self.assertEqual(client.joined_channels, ["#a"])

    def test_the_reply_to_our_own_part_does_not_undo_a_rejoin(self):
        client = self.client(["#a", "#c"])  # #c was parted, then joined again
        client.pending_parts = ["#c"]
        client.prtcl_PART(self.tokens("#c"))
        client.prtcl_JOIN(self.tokens("#c"))
        self.assertEqual(client.joined_channels, ["#a", "#c"])


if __name__ == "__main__":
    unittest.main()
