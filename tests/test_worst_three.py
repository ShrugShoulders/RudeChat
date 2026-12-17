"""A removed server's colours, DCC chats during a save, and passwords sent with /notice."""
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
    from rudechat4.Client import client_history
    from rudechat4.GUI.gui_servers import ServersMixin
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class RemovingAServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def gui(self, shown):
        gui = ServersMixin()
        gui.clients = {name: object() for name in ("a", "b", "c")}
        gui.server_selector_box = QComboBox()
        gui.server_selector_box.addItems(["a", "b", "c"])
        gui.server_selector_box.setCurrentIndex(shown)
        gui.irc_client = gui.clients["abc"[shown]]
        gui.popped_out_channels, gui.channel_topics = {}, {}
        gui.server_colors = {0: {"bg": "A"}, 1: {"bg": "B"}, 2: {"bg": "C"}}
        self.changes = []
        gui.server_selector_box.currentIndexChanged.connect(self.changes.append)
        return gui

    def test_the_shown_server_keeps_an_entry_when_a_later_one_goes(self):
        gui = self.gui(shown=0)
        gui.remove_client("c")
        self.assertEqual(gui.previous_server_index, 0)
        self.assertEqual(gui.server_colors, {0: {"bg": "A"}, 1: {"bg": "B"}})

    def test_colours_move_with_their_rows_and_the_view_is_left_alone(self):
        gui = self.gui(shown=2)
        gui.remove_client("a")
        self.assertEqual(gui.server_colors, {0: {"bg": "B"}, 1: {"bg": "C"}})
        self.assertEqual(gui.previous_server_index, 1)
        self.assertEqual(self.changes, [])


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class SavingDccChats(unittest.TestCase):
    def test_a_save_leaves_the_chat_in_memory_and_out_of_the_file(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        client = make_client(server_name="Net", server="irc.example")
        lock = asyncio.Lock()
        client.gui = types.SimpleNamespace(save_lock=lambda name: lock)
        client.channel_messages = {"irc.example": {"#a": ["one\n"], "=bob": ["hi\n"]}}
        with mock.patch.object(client_history, "G_CONFIG_DIR", folder):
            asyncio.run(client.save_channel_messages())
        self.assertEqual(client.channel_messages["irc.example"]["=bob"], ["hi\n"])
        with open(os.path.join(folder, "channel_messages_Net.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"irc.example": {"#a": ["one\n"]}})


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class NoticeEcho(unittest.TestCase):
    def echo(self, target, text):
        client = make_client(server_name="Net", server="irc.example")
        shown = []

        async def send(line):
            return True

        client.send_user_message = send
        client.show_text = lambda message, store=True: shown.append(message)
        asyncio.run(client.cmd_notice(["/notice", target] + text.split()))
        return shown

    def test_a_password_for_services_is_not_shown(self):
        self.assertEqual(self.echo("NickServ", "identify sekrit"), ["Sent NOTICE to NickServ: <hidden>\n"])

    def test_other_notices_are_shown(self):
        self.assertEqual(self.echo("bob", "hello there"), ["Sent NOTICE to bob: hello there\n"])


if __name__ == "__main__":
    unittest.main()
