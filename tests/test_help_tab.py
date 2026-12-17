"""/help fills its tab every time, on a server with or without topics."""
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class HelpTab(unittest.TestCase):
    def test_a_second_help_writes_the_same_lines(self):
        client = make_client(server_name="Net", server="irc.example", joined_channels=[], cap_who_for_chan=[])
        client.gui = mock.Mock(channel_topics={})
        client.channel_messages = {}
        client.update_gui_channel_list = lambda: None
        client.help_categories = lambda: {"Chat": ["/me", "/msg"]}
        for _ in range(2):
            client.display_help()
            self.assertEqual(client.channel_messages["irc.example"]["!HELP!"], ["Chat:\n", "/me\n", "/msg\n"])
        self.assertEqual(client.joined_channels, ["!HELP!"])
        self.assertEqual(client.gui.channel_topics, {"Net": {"!HELP!": "HELP"}})
        self.assertEqual(client.gui.insert_and_scroll.call_count, 2)


if __name__ == "__main__":
    unittest.main()
