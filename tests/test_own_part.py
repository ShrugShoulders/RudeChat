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
        client.switch_on_join = set()
        client.reselect_after_reconnect = None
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


    def joined(self, **settings):
        client = self.client(["#a"])
        client.__dict__.update(settings)
        client.shown, client.logged, client.piped = [], [], []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.log_event = lambda *args: client.logged.append(args)
        client.pipe_mode_to_pop_out = lambda text, channel: client.piped.append((text, channel))
        client.gui.irc_client = client
        client.prtcl_JOIN(self.tokens("#a"))
        return client

    def test_a_channel_we_asked_to_join_is_shown_when_the_server_confirms(self):
        client = self.client(["#a"])
        client.log_event = client.show_text = lambda *args, **kwargs: None
        client.gui.irc_client = client
        client.is_displayed = lambda: True
        client.switch_on_join = {"#a"}
        client.prtcl_JOIN(self.tokens("#a"))
        client.gui.force_click.assert_called_once_with("#a")
        self.assertEqual(client.switch_on_join, set())

    def test_a_join_we_did_not_ask_for_keeps_the_view(self):
        client = self.client(["#a"])
        client.log_event = client.show_text = lambda *args, **kwargs: None
        client.gui.irc_client = client
        client.is_displayed = lambda: True
        client.prtcl_JOIN(self.tokens("#a"))
        client.gui.force_click.assert_not_called()

    def test_it_stays_put_when_another_server_is_on_screen(self):
        client = self.client(["#a"])
        client.log_event = client.show_text = lambda *args, **kwargs: None
        client.is_displayed = lambda: False
        client.switch_on_join = {"#a"}
        client.prtcl_JOIN(self.tokens("#a"))
        client.gui.force_click.assert_not_called()

    def test_a_refused_join_is_not_switched_to_later(self):
        client = self.client(["#a"])
        client.show_text = client.add_server_message = lambda *args, **kwargs: None
        client.channel_keys = {}
        client.switch_on_join = {"#a"}
        client.m_prtcl_ChannelJoinUnable(types.SimpleNamespace(command="473", params=["connor", "#a", "Cannot join channel (+i)"]))
        self.assertEqual(client.switch_on_join, set())

    def test_our_own_join_is_shown_stored_and_logged(self):
        client = self.joined()
        self.assertEqual(len(client.shown), 1)
        self.assertIn("has joined channel #a", client.shown[0])
        self.assertEqual(client.channel_messages["irc.example"]["#a"], client.shown)
        self.assertEqual(client.logged, [("Net", "#a", "connor has joined channel #a")])

    def test_it_is_shown_even_with_join_and_part_lines_turned_off(self):
        self.assertTrue(self.joined(show_join_part_quit_nick=False).shown)

    def test_a_channel_that_is_not_on_screen_gets_it_in_its_history_only(self):
        client = self.joined(current_channel="#other")
        self.assertEqual(client.shown, [])
        self.assertEqual(len(client.channel_messages["irc.example"]["#a"]), 1)
        self.assertEqual(len(client.logged), 1)

    def test_a_popped_out_channel_gets_it_in_its_window(self):
        client = self.client(["#a"])
        client.gui = mock.Mock(popped_out_channels={"Net": ["#a"]}, channel_topics={})
        client.piped, client.logged = [], []
        client.pipe_mode_to_pop_out = lambda text, channel: client.piped.append(channel)
        client.log_event = lambda *args: client.logged.append(args)
        client.prtcl_JOIN(self.tokens("#a"))
        self.assertEqual(client.piped, ["#a"])


    def left(self, line, **settings):
        client = self.client(["#a", "#b"])
        client.__dict__.update(settings)
        client.shown, client.logged = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.log_event = lambda *args: client.logged.append(args)
        client.pipe_mode_to_pop_out = lambda text, channel: None
        client.gui.irc_client = client
        client.forget_channel_users = lambda channel: None
        client.drop_parted_channel = lambda channel: None
        line(client)
        return client

    def test_our_own_part_is_shown_stored_and_logged_with_the_setting_off(self):
        client = self.left(lambda c: c.prtcl_PART(types.SimpleNamespace(
            hostmask=types.SimpleNamespace(nickname="connor", username="c", hostname="h"), params=["#a", "bye"], tags={})))
        self.assertEqual(len(client.shown), 1)
        self.assertIn("has parted from channel #a: bye", client.shown[0])
        self.assertEqual(client.channel_messages["irc.example"]["#a"], client.shown)
        self.assertEqual(client.logged, [("Net", "#a", "connor has parted from channel #a: bye")])

    def test_someone_elses_part_still_follows_the_setting(self):
        client = self.left(lambda c: c.prtcl_PART(types.SimpleNamespace(
            hostmask=types.SimpleNamespace(nickname="alice", username="a", hostname="h"), params=["#a"], tags={})))
        self.assertEqual((client.shown, client.logged), ([], []))

    def test_our_own_quit_is_shown_and_logged_in_every_channel(self):
        client = self.left(lambda c: c.announce_own_quit("see you"), current_channel="#a")
        self.assertEqual(len(client.shown), 1)  # Only the channel on screen
        self.assertIn("has quit: see you", client.shown[0])
        self.assertEqual([entry[1] for entry in client.logged], ["#a", "#b"])
        self.assertEqual(len(client.channel_messages["irc.example"]["#b"]), 1)

    def test_a_quit_with_no_reason_says_so(self):
        client = self.left(lambda c: c.announce_own_quit(None))
        self.assertTrue(client.logged[0][2].endswith("has quit: No reason"))

    def test_our_quit_skips_private_chats(self):
        client = self.client(["#a", "bob"])
        client.channel_messages, client.logged = {}, []
        client.log_event = lambda *args: client.logged.append(args)
        client.gui = mock.Mock(popped_out_channels={"Net": []})
        client.show_text = lambda *args, **kwargs: None
        client.announce_own_quit("x")
        self.assertEqual([entry[1] for entry in client.logged], ["#a"])


if __name__ == "__main__":
    unittest.main()
