"""The side pane keeps one width, whatever nicknames, channels or servers are listed."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QComboBox, QGridLayout, QListWidget, QTextEdit, QWidget
    from rudechat4.Components.rude_user_list_widget import RudeUserListWidget
except ImportError:  # GUI dependencies are missing
    RudeUserListWidget = None


@unittest.skipIf(RudeUserListWidget is None, "GUI dependencies are missing")
class SidePaneWidth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pane(self):
        window = QWidget()
        layout = QGridLayout(window)
        chat, users, channels, servers = QTextEdit(), RudeUserListWidget(), QListWidget(), QComboBox()
        for row, widget in enumerate((users, channels, servers)):
            layout.addWidget(widget, row, 1)
        layout.addWidget(chat, 0, 0, 3, 1)
        users.follow_width(channels, servers)
        window.resize(900, 500)
        window.show()
        self.app.processEvents()
        self.addCleanup(window.close)
        return chat, users, channels, servers

    def widths(self, widgets):
        self.app.processEvents()
        return [widget.width() for widget in widgets]

    def test_the_names_listed_do_not_change_any_width(self):
        widgets = chat, users, channels, servers = self.pane()
        before = self.widths(widgets)
        for name in ("al", "a_very_long_nickname_indeed_" * 3):
            with self.subTest(name=name[:12]):
                users.clear()
                users.addItem(name)
                channels.addItem("#" + name)
                servers.addItem(name)
                self.assertEqual(self.widths(widgets), before)

    def test_a_bigger_list_font_widens_the_pane(self):
        widgets = chat, users, channels, servers = self.pane()
        users.setStyleSheet("font-size: 10px;")
        small = self.widths(widgets)[1]
        users.setStyleSheet("font-size: 30px;")
        _, large, channel_width, server_width = self.widths(widgets)
        self.assertGreater(large, small)
        self.assertEqual((channel_width, server_width), (large, large))
