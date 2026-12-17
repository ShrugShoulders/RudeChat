"""Closing or leaving a chat moves the view only when that chat was the one being read."""
import asyncio
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QListWidget
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class KeepingTheView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def client(self, current, displayed=True):
        client = make_client(server_name="Net", joined_channels=["#a", "#b", "#c"], current_channel=current)
        rows = QListWidget()
        rows.addItems(client.joined_channels)
        self.moved = mock.Mock()
        client.gui = types.SimpleNamespace(channel_selector_list=rows, force_click=self.moved, channel_topics={},
                                           irc_client=client if displayed else None)
        return client

    def test_closing_another_tab_stays_put(self):
        client = self.client("#c")
        client.keep_view_after_closing("#a")
        self.moved.assert_not_called()
        self.assertEqual(client.gui.channel_selector_list.currentItem().text(), "#c")

    def test_closing_the_tab_being_read_moves_on(self):
        self.client("#c").keep_view_after_closing("#C")
        self.moved.assert_called_once_with()

    def test_a_server_that_is_not_on_screen_leaves_the_view_alone(self):
        self.client("#c", displayed=False).keep_view_after_closing("#c")
        self.moved.assert_not_called()


if __name__ == "__main__":
    unittest.main()
