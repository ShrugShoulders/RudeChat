"""Choosing a channel puts the cursor in the message box, so you can type straight away."""
import types
import unittest
from unittest import mock

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QLineEdit, QListWidget, QVBoxLayout, QWidget
    from rudechat4.rude_gui import RudeGui
    IMPORT_ERROR = None
except ImportError as error:
    IMPORT_ERROR = error


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class ChannelFocus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        window = QWidget()
        layout = QVBoxLayout(window)
        channels, entry = QListWidget(), QLineEdit()
        channels.addItems(["#a", "#b"])
        layout.addWidget(channels)
        layout.addWidget(entry)

        client = types.SimpleNamespace(current_channel=None, server_name="net", highlighted_channels={})
        gui = mock.MagicMock(channel_selector_list=channels, text_field=entry, irc_client=client, log_on=False,
                             list_bg="#000000", list_channel_current_bg="#111111", list_channel_select_bg="#222222")
        gui.switch_channel.side_effect = lambda name: setattr(client, "current_channel", name)
        gui.on_channel_click = lambda: RudeGui.on_channel_click(gui)
        channels.itemClicked.connect(lambda _item: gui.on_channel_click())

        window.show()
        window.activateWindow()
        self.app.processEvents()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        self.gui, self.channels, self.entry = gui, channels, entry

    def click(self, row):
        where = self.channels.visualItemRect(self.channels.item(row)).center()
        QTest.mouseClick(self.channels.viewport(), Qt.MouseButton.LeftButton, pos=where)
        self.app.processEvents()

    def test_clicking_a_channel_moves_the_cursor_to_the_message_box(self):
        self.click(1)
        self.assertEqual(self.gui.irc_client.current_channel, "#b")
        self.assertTrue(self.entry.hasFocus())

    def test_clicking_the_channel_already_open_does_too(self):
        self.click(1)
        self.channels.setFocus()
        self.click(1)
        self.assertTrue(self.entry.hasFocus())

    def test_switching_with_the_keyboard_shortcuts_does_too(self):
        self.channels.setFocus()
        RudeGui.the_force_click(self.gui, 1)
        self.assertEqual(self.gui.irc_client.current_channel, "#b")
        self.assertTrue(self.entry.hasFocus())

    def test_a_channel_chosen_by_the_app_does_too(self):
        # After leaving a channel, closing a pop-out or /query.
        RudeGui.force_click(self.gui, "#b")
        self.assertEqual(self.gui.irc_client.current_channel, "#b")
        self.assertTrue(self.entry.hasFocus())


if __name__ == "__main__":
    unittest.main()
