"""Taking a deleted or renamed server out of the running app."""
import asyncio
import json
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QComboBox
    from rudechat4.Client import client_lists
    from rudechat4.GUI.gui_servers import ServersMixin
except ImportError:  # GUI dependencies are missing
    ServersMixin = None


class Server:
    """A loaded client, as far as unloading one looks at it."""

    def __init__(self, config, log):
        self.config, self.log, self.writer, self.connecting = config, log, object(), False

    async def send_quit(self, message):
        self.log.append("quit")

    async def shutdown_connection(self):
        self.log.append("shutdown")

    def remove_bang_channels(self):
        pass

    async def save_channel_messages(self):
        self.log.append("save")


@unittest.skipIf(ServersMixin is None, "PyQt6 is not available")
class Unloading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = mock.patch.object(client_lists, "G_CONFIG_DIR", self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.log, self.messages = [], []
        gui = self.gui = ServersMixin()
        gui.clients = {"Libera": Server("libera", self.log), "OFTC": Server("oftc", self.log)}
        gui.server_selector_box = QComboBox()
        gui.server_selector_box.addItems(["Libera - 3ms", "OFTC"])
        gui.irc_client = gui.clients["OFTC"]
        gui.pop_out_windows, gui.popped_out_channels, gui.channel_topics = {}, {"Libera": []}, {}
        gui.server_colors, gui.skipped_configs = {}, {}
        gui.pending_moves, gui.moving = {}, set()
        gui.insert_text_widget = self.messages.append

    def write(self, name, text="x"):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_the_client_is_quit_saved_and_removed(self):
        asyncio.run(self.gui.unload_server("libera"))
        self.assertEqual(self.log, ["quit", "shutdown", "save"])
        self.assertEqual(list(self.gui.clients), ["OFTC"])
        self.assertEqual(self.gui.server_selector_box.count(), 1)
        self.assertEqual(self.gui.server_selector_box.currentText(), "OFTC")
        self.assertEqual(self.gui.popped_out_channels, {})

    def test_files_move_after_the_history_is_saved_and_none_is_written_over(self):
        self.write("channel_messages_Libera.json", json.dumps({}))
        self.write("Libera_ignore_list.txt", "old")
        self.write("Freenode_ignore_list.txt", "already there")
        self.gui.pending_moves["libera"] = ("Libera", "Freenode")
        asyncio.run(self.gui.retire_server("libera", None))
        self.assertEqual(sorted(os.listdir(self.folder)),
                         ["Freenode_ignore_list.txt", "Libera_ignore_list.txt", "channel_messages_Freenode.json"])
        self.assertIn("Libera_ignore_list.txt", self.messages[0])
        self.assertEqual(self.gui.pending_moves, {})


if __name__ == "__main__":
    unittest.main()
