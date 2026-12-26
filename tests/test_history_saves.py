"""The history file is written only when there is something new to write."""
import asyncio
import unittest
from unittest import mock

from test_history_address import ChangedAddress, client_history, make_client


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class UnchangedHistory(unittest.TestCase):
    setUp, client, saved = ChangedAddress.setUp, ChangedAddress.client, ChangedAddress.saved

    def writes(self, client):
        with mock.patch.object(client_history, "write_text_atomically_sync",
                               wraps=client_history.write_text_atomically_sync) as write:
            asyncio.run(client.save_channel_messages())
        return write.call_count

    def test_only_a_change_is_written(self):
        client = self.client("irc.example")
        client.channel_messages = {"irc.example": {"#a": ["one\n"]}}
        self.assertEqual(self.writes(client), 1)
        self.assertEqual(self.writes(client), 0)
        client.channel_messages["irc.example"]["#a"].append("two\n")
        self.assertEqual(self.writes(client), 1)
        client.channel_messages["irc.example"]["#a"][0] = "edited\n"
        self.assertEqual(self.writes(client), 1)
        self.assertEqual(self.saved(), {"irc.example": {"#a": ["edited\n", "two\n"]}})


if __name__ == "__main__":
    unittest.main()
