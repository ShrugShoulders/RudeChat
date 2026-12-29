"""After a reconnect the tab that was selected before is selected again, once it exists. No network, no GUI."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

import test_notice
from test_capabilities import RudeChatClient


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Reselect(unittest.TestCase):
    def client(self, current="#a", displayed=True):
        client = test_notice.Notices.client(test_notice.Notices())
        self.clicked = []
        client.gui = SimpleNamespace(irc_client=None, force_click=lambda channel: self.clicked.append(channel),
                                     download_channel_list=SimpleNamespace(clear=lambda: None))
        client.gui.irc_client = client if displayed else object()
        for name in ("motd_dict", "whois_data", "who_user_data", "user_hostmasks", "user_realnames", "account_cache", "away_users_dict",
                     "channel_users", "user_modes", "mode_to_symbol", "pending_join_keys"):
            setattr(client, name, {})
        for name in ("joined_channels", "motd_lines", "pending_parts", "cap_who_for_chan"):
            setattr(client, name, [])
        for name in ("names_pending", "switch_on_join", "whois_executed", "whois_requested"):
            setattr(client, name, set())
        client.chantypes = ["#"]
        client.dm_list = ["NickServ"]
        client.reselect_after_reconnect = None
        client.tasks = {}
        client.current_channel = current
        client.update_gui_channel_list = lambda: None
        return client

    def click_on_select(self, client):
        """What the real GUI does: clicking a tab makes it the client's current channel."""
        client.gui.force_click = lambda channel: (self.clicked.append(channel), setattr(client, "current_channel", channel))

    def test_reset_remembers_the_selected_tab_and_still_clears_it(self):
        client = self.client("#Python")
        client.reset_state()
        self.assertEqual(client.current_channel, "")
        self.assertEqual(client.reselect_after_reconnect, "#python")

    def test_a_second_reset_does_not_forget_it(self):
        client = self.client("#a")
        client.reset_state()
        client.reset_state()   # Nothing is selected now
        self.assertEqual(client.reselect_after_reconnect, "#a")

    def test_the_channel_is_selected_when_its_join_is_confirmed(self):
        client = self.client("#a")
        client.reset_state()
        client.joined_channels = ["#a", "#b"]
        self.click_on_select(client)
        client.switch_to_joined("#b")
        self.assertEqual(self.clicked, [])      # Another channel came back first: no change
        client.switch_to_joined("#a")
        self.assertEqual(self.clicked, ["#a"])
        self.assertEqual(client.current_channel, "#a")
        self.assertIsNone(client.reselect_after_reconnect)

    def test_the_servers_spelling_is_matched_and_used(self):
        client = self.client("#python")
        client.reset_state()
        client.joined_channels = ["#Python"]    # The JOIN handler has put the server's spelling here
        client.switch_to_joined("#Python")
        self.assertEqual(self.clicked, ["#Python"])

    def test_it_is_selected_only_once(self):
        client = self.client("#a")
        client.reset_state()
        client.joined_channels = ["#a"]
        self.click_on_select(client)
        client.switch_to_joined("#a")
        client.current_channel = ""
        client.switch_to_joined("#a")
        self.assertEqual(self.clicked, ["#a"])

    def test_a_tab_the_user_picked_meanwhile_is_left_alone(self):
        client = self.client("#a")
        client.reset_state()
        client.joined_channels = ["#a", "#b"]
        client.current_channel = "#b"           # The user clicked #b while the connection was coming back
        client.switch_to_joined("#a")
        self.assertEqual(self.clicked, [])
        self.assertIsNone(client.reselect_after_reconnect)

    def test_a_server_that_is_not_on_screen_is_left_alone(self):
        client = self.client("#a", displayed=False)
        client.reset_state()
        client.joined_channels = ["#a"]
        client.switch_to_joined("#a")
        self.assertEqual(self.clicked, [])

    def test_a_channel_that_was_not_rejoined_selects_nothing(self):
        client = self.client("#a")
        client.reset_state()
        client.joined_channels = ["#b"]
        client.switch_to_joined("#b")
        self.assertEqual(self.clicked, [])

    def test_a_private_chat_is_selected_once_the_chats_are_back(self):
        client = self.client("NickServ")
        client.reset_state()
        self.assertEqual(client.reselect_after_reconnect, "nickserv")
        client.replace_dms_in_gui()
        client.reselect_previous()
        self.assertEqual(self.clicked, ["NickServ"])

    def test_a_channel_is_not_selected_before_it_is_joined(self):
        client = self.client("#a")
        client.reset_state()
        client.replace_dms_in_gui()
        client.reselect_previous()   # Only private chats are back so far
        self.assertEqual(self.clicked, [])
        self.assertEqual(client.reselect_after_reconnect, "#a")

    def test_reconnect_selects_the_private_chat_it_came_from(self):
        client = self.client("NickServ")
        client.disconnect_requested = False
        client.znc_connection = False
        client.reconnecting = False
        client.add_server_message = lambda text, in_view=False: None
        client.show_text = lambda text, store=True: None
        client.restart_who_tasks = lambda: None

        async def connect(config_file):
            return None
        client.connect = connect

        async def instant(delay):
            return None
        with mock.patch("asyncio.sleep", instant):
            self.assertTrue(asyncio.run(client.reconnect("Example")))
        self.assertEqual(self.clicked, ["NickServ"])


if __name__ == "__main__":
    unittest.main()
