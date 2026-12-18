"""The tree of servers and channels: what it shows, and what clicking it does."""
import os
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor
    from PyQt6.QtWidgets import QApplication, QComboBox, QListWidget, QWidget
    from rudechat4.Components.rude_server_tree import RudeServerTree
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e

MENTION, ACTIVITY = "#aa0000", "#0000aa"


def client(name, channels, marks=None, who=None):
    return types.SimpleNamespace(server_name=name, joined_channels=channels, chantypes="#", current_channel=None,
                                 highlighted_channels={name: marks or {}}, mention_note_color=MENTION,
                                 cap_who_for_chan=list(channels if who is None else who))


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class ServerTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        here = client("libera", ["#a", "bob"])
        there = client("oftc", ["carol", "#c", "#popped"], {"#c": {"bg": MENTION, "index": 1}})
        self.gui = gui = QWidget()
        gui.clients = {"libera": here, "oftc": there}
        gui.irc_client = here
        gui.popped_out_channels = {"oftc": ["#popped"]}
        gui.list_channel_fg = "#eeeeee"
        gui.list_channel_needwho_fg = "#888888"
        gui.server_selector_box = QComboBox()
        gui.server_selector_box.addItems(["libera - 20ms", "oftc"])
        gui.channel_selector_list = QListWidget()
        gui.channel_selector_list.addItems(["#a", "bob"])
        gui.channel_selector_list.item(1).setBackground(QColor(ACTIVITY))
        self.done = []
        gui.text_field = QWidget()
        gui.get_channel_selector_items = lambda: [gui.channel_selector_list.item(i).text()
                                                  for i in range(gui.channel_selector_list.count())]

        def select(server):
            self.done.append(("server", server))
            gui.irc_client = gui.clients[server]
            gui.channel_selector_list.clear()
            gui.channel_selector_list.addItems(["#c", "carol"])

        gui.find_and_select_server = select
        gui.force_click = lambda channel: self.done.append(("channel", channel))
        self.tree = RudeServerTree(gui)
        self.tree.refresh()

    def rows(self):
        out = {}
        for index in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(index)
            out[top.text(0)] = [top.child(row).text(0) for row in range(top.childCount())]
        return out

    def background(self, item):
        brush = item.background(0)
        return None if brush.style() == Qt.BrushStyle.NoBrush else brush.color().name()

    def test_every_server_is_listed_with_its_channels_and_marks(self):
        self.assertEqual(self.rows(), {"libera - 20ms": ["#a", "bob"], "oftc": ["carol", "#c"]})  # DMs first, as in the list
        self.assertEqual(self.background(self.tree.topLevelItem(0).child(1)), ACTIVITY)
        self.assertEqual(self.background(self.tree.topLevelItem(1).child(1)), MENTION)

    def foreground(self, server, channel):
        for index in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(index)
            if top.text(0).split(" ")[0] == server:
                for row in range(top.childCount()):
                    if top.child(row).text(0) == channel:
                        return top.child(row).foreground(0).color().name()

    def test_a_channel_still_waiting_for_its_who_is_dim_on_a_server_that_is_not_on_screen(self):
        self.gui.clients["oftc"].cap_who_for_chan.remove("#c")
        self.tree.refresh()
        self.assertEqual(self.foreground("oftc", "#c"), "#888888")
        self.assertEqual(self.foreground("oftc", "carol"), "#eeeeee")

    def test_it_brightens_when_the_who_arrives(self):
        self.gui.clients["oftc"].cap_who_for_chan.remove("#c")
        self.tree.refresh()
        self.gui.clients["oftc"].cap_who_for_chan.append("#c")
        self.tree.refresh()
        self.assertEqual(self.foreground("oftc", "#c"), "#eeeeee")

    def test_a_change_appears_on_the_next_look(self):
        self.gui.clients["oftc"].joined_channels.append("#new")
        self.gui.channel_selector_list.item(0).setBackground(QColor(MENTION))
        self.tree.refresh()
        self.assertIn("#new", self.rows()["oftc"])
        self.assertEqual(self.background(self.tree.topLevelItem(0).child(0)), MENTION)

    def test_the_heading_is_asked_to_count_again_after_a_change(self):
        counted = []
        self.gui.update_channel_label = lambda: counted.append(True)
        self.gui.clients["oftc"].joined_channels.append("#new")
        self.tree.refresh()
        self.tree.refresh()
        self.assertEqual(counted, [True])

    def test_a_folded_server_stays_folded_and_shows_a_mention(self):
        self.tree.topLevelItem(1).setExpanded(False)
        self.gui.clients["oftc"].joined_channels.append("#new")
        self.tree.refresh()
        self.assertFalse(self.tree.topLevelItem(1).isExpanded())
        self.assertEqual(self.background(self.tree.topLevelItem(1)), MENTION)

    def test_clicking_a_channel_on_another_server_switches_to_both(self):
        self.tree.open_item(self.tree.topLevelItem(1).child(1))
        self.assertEqual(self.done, [("server", "oftc"), ("channel", "#c")])
        self.app.processEvents()

    def test_clicking_a_channel_here_does_not_reload_the_server(self):
        self.tree.open_item(self.tree.topLevelItem(0).child(1))
        self.assertEqual(self.done, [("channel", "bob")])

    def test_clicking_a_server_shows_it(self):
        self.tree.open_item(self.tree.topLevelItem(1))
        self.assertEqual(self.done, [("server", "oftc")])


if __name__ == "__main__":
    unittest.main()
