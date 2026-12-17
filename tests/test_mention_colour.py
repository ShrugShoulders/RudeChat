"""A mention highlight stays when ordinary messages follow, whatever colour is chosen for it."""
import asyncio
import types
import unittest

try:
    from PyQt6.QtWidgets import QApplication, QListWidget
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class CustomMentionColour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def client(self):
        client = make_client(joined_channels=["#a"], current_channel="#b",
                             activity_note_color="#008000", mention_note_color="#ff00ff")
        self.channels = QListWidget()
        self.channels.addItem("#a")
        client.gui = types.SimpleNamespace(channel_selector_list=self.channels, irc_client=client)
        return client

    def colour(self):
        return self.channels.item(0).background().color().name()

    def test_an_ordinary_message_leaves_it(self):
        client = self.client()
        client.highlight_channel("#a")
        client._highlight_channel_by_name("#a", 0)
        self.assertEqual(self.colour(), "#ff00ff")

    def test_an_action_leaves_it_too(self):
        client = self.client()
        client.highlight_channel("#a")
        client.gui.popped_out_channels = {}
        client.save_highlight = lambda *a, **k: None
        client.highlight_server = lambda *a, **k: None
        client.channel_messages, client.server, client.use_time_stamp = {}, "host", False
        client.ansi_color_nickname = lambda nick: nick
        client.color_message_mentions = lambda channel, text: text
        client.log_message = lambda *a, **k: None
        asyncio.run(client.handle_action_ctcp("", "bob", "#a", "waves"))
        self.assertEqual(self.colour(), "#ff00ff")

    def test_a_quiet_channel_still_shows_activity(self):
        client = self.client()
        client._highlight_channel_by_name("#a", 0)
        self.assertEqual(self.colour(), "#008000")


if __name__ == "__main__":
    unittest.main()
