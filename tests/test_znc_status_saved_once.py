"""A ZNC *status message goes into the history once."""
import asyncio
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class StatusMessages(unittest.TestCase):
    def test_each_kind_of_message_is_saved_once(self):
        for text, current, popped in (("Hello", "*status", []), ("Hello", "#a", []),
                                      ("Disconnected from IRC", "#a", []), ("Hello", "#a", ["*status"])):
            with self.subTest(text=text, current=current, popped=popped):
                client = make_client(server_name="Net", server="irc.example", nickname="connor", current_channel=current)
                client.gui = mock.Mock(popped_out_channels={"Net": popped})
                saved = []
                client.save_message = lambda *args, **kwargs: saved.append(args)
                client.log_message = lambda *args, **kwargs: None
                client.ensure_dm_tab = client.pip_to_pop_out = mock.AsyncMock()
                client.is_it_a_mention = lambda message: False
                client.highlight_channel_if_not_current = client.display_message = lambda *args, **kwargs: None
                asyncio.run(client.prepare_direct_message("*status", "connor", text, "[10:00] ", "", False))
                self.assertEqual(len(saved), 1)


if __name__ == "__main__":
    unittest.main()
