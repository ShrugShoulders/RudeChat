"""Lines about the connection and the server go to the server tab, not into the chat on screen. No network."""
import types
import unittest

import irctokens

import test_sasl_client as sasl
from test_capabilities import RudeChatClient


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ServerTab(unittest.TestCase):
    def client(self, current_channel="#chat", displayed=True):
        client = sasl.make_client(registering=False, motd_lines=[])
        del client.add_server_message   # The real ones, so what reaches the screen is what the test sees
        del client.show_text
        client.current_channel = current_channel
        client.highlight_server = lambda **kwargs: None
        client.screen = []
        client.gui = types.SimpleNamespace(irc_client=client if displayed else None, showing_startup=False,
                                           insert_text_widget=client.screen.append, popped_out_channels={})
        return client

    def tab(self, client):
        return client.motd_dict.get("test", "")

    def test_a_server_line_stays_out_of_a_channel(self):
        client = self.client()
        client.add_server_message("TLS connected")
        self.assertEqual(client.screen, [])
        self.assertEqual(self.tab(client), "TLS connected\n")

    def test_the_server_tab_on_screen_gets_the_line_at_once(self):
        client = self.client(current_channel=None)
        client.add_server_message("TLS connected")
        self.assertEqual(client.screen, ["TLS connected\n"])

    def test_another_servers_tab_is_not_drawn_on_screen(self):
        client = self.client(current_channel=None, displayed=False)
        client.add_server_message("TLS connected")
        self.assertEqual(client.screen, [])

    def test_the_start_up_screen_is_left_alone(self):
        client = self.client(current_channel=None)
        client.gui.showing_startup = True
        client.add_server_message("TLS connected")
        self.assertEqual(client.screen, [])

    def test_an_alert_is_in_the_chat_and_the_tab_once_each(self):
        for current in ("#chat", None):
            client = self.client(current_channel=current)
            client.show_server_alert("Disconnected: reset\n")
            self.assertEqual(client.screen, ["Disconnected: reset\n"], current)
            self.assertEqual(self.tab(client), "Disconnected: reset\n")

    def test_an_alert_during_registration_still_reaches_an_open_server_tab(self):
        client = self.client(current_channel=None)
        client.registering = True
        client.show_server_alert("Refused\n")
        self.assertEqual(client.screen, ["Refused\n"])

    def test_a_reply_you_asked_for_is_drawn_once_on_the_server_tab(self):
        client = self.client(current_channel=None)
        client.expect_reply("admin")
        client.prtcl_info_reply(irctokens.tokenise(":s 256 bob :Administrative info"))
        self.assertEqual(len(client.screen), 1)

    def test_lines_in_the_receive_loop_for_001_and_005_are_kept(self):
        client = self.client()
        for line in (":s 001 bob :Welcome to the network", ":s 005 bob NICKLEN=30 :are supported"):
            client.server_message_handler(irctokens.tokenise(line))
        self.assertIn("Welcome to the network", self.tab(client))
        self.assertIn("NICKLEN=30", self.tab(client))


if __name__ == "__main__":
    unittest.main()
