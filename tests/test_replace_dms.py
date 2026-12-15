"""Check that a client puts its own saved private chats back in its channel list. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import unittest

from test_capabilities import make_client as base_client, RudeChatClient


def make_client(dm_list, joined_channels, on_screen):
    """A client with the given saved chats and joined channels. ``on_screen`` is what the GUI shows."""
    client = base_client()
    client.casemapping = "rfc1459"
    client.dm_list = list(dm_list)
    client.joined_channels = list(joined_channels)
    client.redraws = 0
    client.gui.get_channel_selector_items = lambda: list(on_screen)
    client.update_gui_channel_list = lambda: setattr(client, "redraws", client.redraws + 1)
    return client


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ReplaceDms(unittest.TestCase):
    def test_saved_chats_go_ahead_of_the_channels(self):
        client = make_client(["alice", "bob"], ["#x", "#y"], on_screen=[])
        client.replace_dms_in_gui()
        self.assertEqual(client.joined_channels, ["alice", "bob", "#x", "#y"])
        self.assertEqual(client.redraws, 1)

    def test_a_chat_with_the_same_name_on_the_displayed_server_does_not_hide_ours(self):
        client = make_client(["NickServ", "bob"], ["#x"], on_screen=["NickServ", "#other"])
        client.replace_dms_in_gui()
        self.assertEqual(client.joined_channels, ["NickServ", "bob", "#x"])

    def test_chats_the_screen_still_shows_after_a_reconnect_are_added_back(self):
        client = make_client(["alice"], [], on_screen=["alice", "#x"])  # reset_state has emptied the client.
        client.replace_dms_in_gui()
        self.assertEqual(client.joined_channels, ["alice"])

    def test_a_chat_already_open_is_not_added_twice(self):
        client = make_client(["alice"], ["#x", "alice"], on_screen=[])
        client.replace_dms_in_gui()
        self.assertEqual(client.joined_channels, ["#x", "alice"])

    def test_an_open_chat_in_another_case_is_not_added_twice(self):
        client = make_client(["Alice"], ["#x", "alice"], on_screen=[])
        client.replace_dms_in_gui()
        self.assertEqual(client.joined_channels, ["#x", "alice"])

    def test_a_chat_listed_twice_in_the_saved_file_is_added_once(self):
        client = make_client(["alice", "alice", "Alice"], ["#x"], on_screen=[])
        client.replace_dms_in_gui()
        self.assertEqual(client.joined_channels, ["alice", "#x"])

    def test_no_saved_chats_changes_nothing(self):
        client = make_client([], ["#x"], on_screen=["#y"])
        client.replace_dms_in_gui()
        self.assertEqual(client.joined_channels, ["#x"])


if __name__ == "__main__":
    unittest.main()
