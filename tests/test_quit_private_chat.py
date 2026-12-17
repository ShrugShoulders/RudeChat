"""A quit is shown once in the private chat with that user, however many channels we shared."""
import types
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class QuitInPrivateChat(unittest.TestCase):
    def quit(self, shared, current="bob", popped=()):
        client = make_client(server_name="Net", server="irc.example", dm_list=["bob"], current_channel=current)
        client.gui = mock.Mock(popped_out_channels={"Net": list(popped)})
        client.channel_users = {channel: ["Bob"] for channel in shared}
        client.channel_messages = {}
        client.show_full_hostmask, client.show_join_part_quit_nick, client.mode_values = False, True, []
        client.away_users_dict = {"Bob": "gone"}
        client.friends = mock.Mock()
        self.shown, self.popped = [], []
        client.show_text = lambda message, store=True: self.shown.append(message)
        client.pipe_mode_to_pop_out = lambda message, channel: self.popped.append(channel)
        client.update_user_selector_list = lambda channel: None
        client.prtcl_QUIT(types.SimpleNamespace(hostmask=types.SimpleNamespace(nickname="Bob"), params=["bye"], tags={}))
        self.assertEqual(client.away_users_dict, {})
        client.friends.mark_offline.assert_called_once_with("Bob")
        return client.channel_messages.get("irc.example", {}).get("bob", [])

    def test_one_line_with_none_or_several_shared_channels(self):
        for shared in ((), ("#a", "#b")):
            with self.subTest(shared=shared):
                self.assertEqual(len(self.quit(shared)), 1)
                self.assertEqual(len(self.shown), 1)

    def test_it_is_kept_for_a_chat_that_is_not_on_screen(self):
        self.assertEqual(len(self.quit((), current="#a")), 1)
        self.assertEqual(self.shown, [])

    def test_a_popped_out_chat_gets_it_in_its_window(self):
        self.quit(("#a",), current="#a", popped=["bob"])
        self.assertEqual(self.popped, ["bob"])


if __name__ == "__main__":
    unittest.main()
