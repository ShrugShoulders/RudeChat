"""History belongs to the server, so it follows a change of the server's address."""
import asyncio
import json
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

try:
    from rudechat4.Client import client_history
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class ChangedAddress(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = mock.patch.object(client_history, "G_CONFIG_DIR", self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = os.path.join(self.folder, "channel_messages_Net.json")

    def client(self, server):
        client = make_client(server_name="Net", server=server)
        lock = asyncio.Lock()
        client.gui = types.SimpleNamespace(save_lock=lambda name: lock)
        return client

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def saved(self):
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)

    def test_history_from_an_earlier_address_is_shown_first_and_stored_once(self):
        self.write({"old.example": {"#a": ["one\n"], "bob": ["hi\n"]}, "new.example": {"#a": ["two\n"]}})
        for _ in range(2):  # A second start must not double anything
            client = self.client("new.example")
            asyncio.run(client.load_channel_messages())
            self.assertEqual(client.channel_messages, {"new.example": {"#a": ["one\n", "two\n"], "bob": ["hi\n"]}})
            asyncio.run(client.save_channel_messages())
            self.assertEqual(self.saved(), {"new.example": {"#a": ["one\n", "two\n"], "bob": ["hi\n"]}})

    def test_a_new_address_taken_up_at_reconnect_keeps_the_history(self):
        self.write({"old.example": {"#a": ["one\n"]}})
        client = self.client("old.example")
        asyncio.run(client.load_channel_messages())
        client.history_for("#a").append("two\n")
        client._connection_settings = lambda config: {"server": "new.example"}
        client.show_text = lambda *a, **k: None
        client.refresh_connection_settings("net")
        self.assertEqual(client.history_for("#a"), ["one\n", "two\n"])
        asyncio.run(client.save_channel_messages())
        self.assertEqual(self.saved(), {"new.example": {"#a": ["one\n", "two\n"]}})

    def test_going_back_to_the_first_address_keeps_everything(self):
        self.write({"old.example": {"#a": ["one\n"]}})
        client = self.client("old.example")
        asyncio.run(client.load_channel_messages())
        client._connection_settings = lambda config: {"server": self.address}
        client.show_text = lambda *a, **k: None
        for self.address in ("new.example", "old.example"):
            client.refresh_connection_settings("net")
            asyncio.run(client.save_channel_messages())
        self.assertEqual(self.saved(), {"old.example": {"#a": ["one\n"]}})

    def damaged(self, content, name="channel_messages_Net.json.damaged"):
        with open(os.path.join(self.folder, name), "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_a_damaged_file_is_kept_aside_and_the_server_still_loads(self):
        for number, content in enumerate((b"\xff\xfe junk", b'{"host": {"#a": ["half', b"[1, 2]"), 1):
            with open(self.path, "wb") as handle:
                handle.write(content)
            client = self.client("host")
            told = []
            client.add_server_message = lambda text, in_view=False, into=told: into.append(text)
            asyncio.run(client.load_channel_messages())
            self.assertEqual(client.channel_messages, {})
            name = "channel_messages_Net.json.damaged" + ("" if number == 1 else f".{number}")
            self.damaged(content, name)
            self.assertIn(name, told[0])

    def test_a_save_does_not_write_over_a_damaged_file(self):
        client = self.client("host")
        client.add_server_message = lambda text, in_view=False: None
        client.channel_messages = {"host": {"#a": ["new\n"]}}
        with open(self.path, "wb") as handle:
            handle.write(b"broken")
        asyncio.run(client.save_channel_messages())
        self.damaged(b"broken")
        self.assertEqual(self.saved(), {"host": {"#a": ["new\n"]}})

    def test_a_damaged_file_that_cannot_be_moved_is_left_alone(self):
        client = self.client("host")
        client.channel_messages = {"host": {"#a": ["new\n"]}}
        with open(self.path, "wb") as handle:
            handle.write(b"broken")
        with mock.patch.object(client_history.os, "replace", side_effect=OSError("read only")):
            asyncio.run(client.save_channel_messages())
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), b"broken")


if __name__ == "__main__":
    unittest.main()
