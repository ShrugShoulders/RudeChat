"""A /me that names you counts as a mention, and a bare /me shows no stray text."""
import asyncio
import types
import unittest

try:
    from PyQt6.QtWidgets import QApplication, QListWidget
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class ActionMentions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def act(self, text, sender="bob"):
        client = make_client(joined_channels=["#a"], current_channel="#b", mentions={}, channel_messages={},
                             highlighted_channels={}, activity_note_color="#008000", mention_note_color="#ff00ff",
                             use_time_stamp=False, server="host", statusmsg="@+", detached_channels=[])
        self.channels = QListWidget()
        self.channels.addItem("#a")
        client.gui.channel_selector_list = self.channels
        client.gui.irc_client = client
        client.gui.popped_out_channels = {}
        client.ansi_color_nickname = lambda nick: nick
        client.color_message_mentions = lambda channel, line: line
        client.log_message = client.highlight_server = lambda *a, **k: None
        self.alerts = []

        async def alert(*args):
            self.alerts.append(args)

        client.notify_user_of_mention = alert
        asyncio.run(client.handle_action_ctcp("", sender, "#a", text))
        return client

    def test_naming_you_is_a_mention(self):
        client = self.act("waves at rude")
        self.assertEqual(client.mentions["#a"], [" * bob waves at rude"])
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(client.highlighted_channels["Example"]["#a"]["bg"], "#ff00ff")

    def test_other_actions_only_show_activity(self):
        client = self.act("waves")
        self.assertEqual((client.mentions, self.alerts), ({}, []))
        self.assertEqual(self.channels.item(0).background().color().name(), "#008000")

    def test_your_own_replayed_action_is_not_a_mention(self):
        client = self.act("is rude", sender="rude")
        self.assertEqual(client.mentions, {})

    def test_a_bare_me_has_no_stray_text(self):
        client = self.act(None)
        self.assertEqual(client.channel_messages["host"]["#a"], ["* bob \n"])


if __name__ == "__main__":
    unittest.main()
