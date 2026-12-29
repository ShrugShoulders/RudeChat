"""Recolouring channels for WHO keeps the open channel's background."""
import types
import unittest

try:
    from PyQt6.QtGui import QColor
    from PyQt6.QtWidgets import QApplication, QListWidget
    from rudechat4.GUI.gui_users import UserListMixin
except ImportError:  # GUI dependencies are missing
    QApplication = None


@unittest.skipIf(QApplication is None, "PyQt6 is not available")
class OpenChannelBackground(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_it_stays_while_who_replies_arrive(self):
        channels = QListWidget()
        channels.addItems(["#open", "#other", "#mentioned"])
        client = types.SimpleNamespace(activity_note_color="#008000", mention_note_color="#aa3333",
                                       cap_who_for_chan=[], current_channel="#open")
        gui = types.SimpleNamespace(irc_client=client, channel_selector_list=channels, list_bg="#000000",
                                    list_channel_fg="#ffffff", list_channel_needwho_fg="#888888",
                                    list_channel_current_bg="#2986cc", list_channel_select_bg="#123456")
        channels.item(2).setBackground(QColor("#aa3333"))

        def backgrounds():
            UserListMixin.highlight_who_channels(gui)
            return [channels.item(i).background().color().name() for i in range(3)]

        channels.item(0).setBackground(QColor("#2986cc"))
        for captured in ([], ["#other"], ["#other", "#open"]):
            client.cap_who_for_chan = captured
            self.assertEqual(backgrounds(), ["#2986cc", "#000000", "#aa3333"], captured)
        # Only detached channels are dimmed, so a channel with no WHO yet looks like the others
        self.assertEqual({channels.item(i).foreground().color().name() for i in range(3)}, {"#ffffff"})

        channels.item(0).setBackground(QColor("#123456"))  # Opened from the keyboard or a command
        self.assertEqual(backgrounds()[0], "#123456")

        client.current_channel = "#other"
        self.assertEqual(backgrounds()[:2], ["#000000", "#2986cc"])


if __name__ == "__main__":
    unittest.main()
