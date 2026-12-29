"""A refused message (404) is reported in the chat it was sent to, on its own line."""
import asyncio
import types
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class CannotSend(unittest.TestCase):
    def refused(self, target, current="#a", window=None):
        client = make_client(server="irc.example", joined_channels=["#a", "#b"], current_channel=current)
        client.channel_messages = {}
        client.pop_out_window = lambda channel: window
        server, self.shown = [], []
        client.add_server_message = lambda text, in_view=False, into=server: into.append(text)
        client.show_text = lambda message, store=True: self.shown.append(message)
        asyncio.run(client.bprtcl_to_server(
            types.SimpleNamespace(command="404", source="s", params=["me", target, "Cannot send"])))
        self.assertEqual(server, [f"{target}: Cannot send\n"])
        return client.channel_messages.get("irc.example", {})

    def test_the_channel_on_screen_shows_and_keeps_it(self):
        self.assertEqual(self.refused("#A"), {"#a": ["#A: Cannot send\n"]})
        self.assertEqual(self.shown, ["#A: Cannot send\n"])

    def test_another_channel_keeps_it_for_later(self):
        self.assertEqual(list(self.refused("#b")), ["#b"])
        self.assertEqual(self.shown, [])

    def test_a_popped_out_channel_gets_it_in_its_window(self):
        window = mock.Mock()
        self.refused("#b", window=window)
        window.insert_text.assert_called_once_with("#b: Cannot send")

    def test_a_target_without_a_tab_is_shown_where_we_are(self):
        self.assertEqual(self.refused("#other"), {})
        self.assertEqual(self.shown, ["#other: Cannot send\n"])


if __name__ == "__main__":
    unittest.main()
