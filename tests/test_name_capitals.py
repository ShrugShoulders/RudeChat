"""A server name whose capitals changed keeps its history and lists, also where file names are case-sensitive."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

try:
    from rudechat4.Client import client_lists
    from rudechat4.rude_client import RudeChatClient
except ImportError:  # GUI dependencies are missing
    client_lists = None


@unittest.skipIf(client_lists is None, "PyQt6 is not available")
class MatchingFileCapitals(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = mock.patch.object(client_lists, "G_CONFIG_DIR", self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def match(self, name):
        client = RudeChatClient.__new__(RudeChatClient)
        client.server_name = name
        client.match_file_capitals()

    def write(self, name, text):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_every_file_of_the_server_takes_the_new_capitals(self):
        old = ["channel_messages_libera.json", "libera_away_users.json", "libera_ignore_list.txt",
               "libera_open_dms.txt", "libera_friend_list.txt", "other_open_dms.txt"]
        for name in old:
            self.write(name, name)
        self.match("Libera")
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(
            ["channel_messages_Libera.json", "Libera_away_users.json", "Libera_ignore_list.txt",
             "Libera_open_dms.txt", "Libera_friend_list.txt", "other_open_dms.txt"]))
        with open(os.path.join(self.folder, "Libera_ignore_list.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "libera_ignore_list.txt")


if __name__ == "__main__":
    unittest.main()
