"""A topic change is announced once, in whichever window shows the channel."""
import types
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class LiveTopic(unittest.TestCase):
    def change(self, window=None):
        client = make_client(server_name="Net", server="irc.example", current_channel="#a")
        client.gui = mock.Mock(channel_topics={}, popped_out_channels={"Net": ["#a"] if window else []},
                               pop_out_windows={("Net", "#a"): [None, window]} if window else {})
        client.gui.irc_client = client
        client.channel_messages = {}
        self.shown = []
        client.show_text = lambda message, store=True: self.shown.append(message)
        client.bprtcl_topic(types.SimpleNamespace(command="TOPIC", params=["#a", "New"]))
        return client

    def test_the_main_window_has_one_prefix(self):
        self.change()
        self.assertEqual(self.shown, ["Topic has been changed to: New\n"])

    def test_a_popped_out_channel_gets_the_notice_and_the_topic(self):
        window = mock.Mock()
        self.change(window)
        window.insert_text.assert_called_once_with("Topic has been changed to: New")
        window.set_topic.assert_called_once_with()
        self.assertEqual(self.shown, [])


if __name__ == "__main__":
    unittest.main()
