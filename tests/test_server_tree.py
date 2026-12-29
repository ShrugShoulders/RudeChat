"""The tree of servers and channels: what it shows, and what clicking it does."""
import os
import types
import unittest
from unittest import mock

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

    def test_nothing_is_rebuilt_while_a_mouse_button_is_down(self):
        row = self.tree.topLevelItem(0)
        self.gui.server_selector_box.setItemText(0, "libera - 99ms")
        held = "rudechat4.Components.rude_server_tree.QApplication.mouseButtons"
        with mock.patch(held, return_value=Qt.MouseButton.LeftButton):
            self.tree.refresh()
        self.assertIs(self.tree.topLevelItem(0), row)
        self.tree.refresh()
        self.assertEqual(self.tree.topLevelItem(0).text(0), "libera - 99ms")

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

    def test_a_channel_without_its_who_is_not_dimmed(self):
        self.gui.clients["oftc"].cap_who_for_chan.remove("#c")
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

@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class ZncState(unittest.TestCase):
    """A ZNC network that is not on IRC, and channels ZNC has detached."""
    setUpClass = classmethod(ServerTree.setUpClass.__func__)
    rows = ServerTree.rows

    def setUp(self):
        ServerTree.setUp(self)
        for one in self.gui.clients.values():
            one.casefold = str.lower
        there = self.gui.clients["oftc"]
        there.detached_channels = ["#quiet", "#C"]
        there.znc_on_irc = False
        self.attached = []
        there.cmd_attach = lambda args: self.attached.append(args[1]) or self.noop()
        there.loop = None
        self.tree.refresh()

    async def noop(self):
        return None

    def test_a_network_that_is_not_on_irc_says_so(self):
        self.assertIn("oftc (ZNC: not on IRC)", self.rows())

    def test_detached_channels_are_listed_dim_and_marked(self):
        rows = self.rows()["oftc (ZNC: not on IRC)"]
        self.assertIn("#quiet (detached)", rows)
        self.assertNotIn("#C (detached)", rows)  # #c is joined: one entry, whatever the capitals
        top = self.tree.topLevelItem(1)
        item = next(top.child(row) for row in range(top.childCount()) if top.child(row).text(0).startswith("#quiet"))
        self.assertEqual(item.foreground(0).color().name(), "#888888")

    def test_clicking_a_detached_channel_attaches_it(self):
        item = next(self.tree.topLevelItem(1).child(row) for row in range(self.tree.topLevelItem(1).childCount())
                    if self.tree.topLevelItem(1).child(row).text(0).startswith("#quiet"))
        with mock.patch("rudechat4.Components.rude_server_tree.spawn", side_effect=lambda coro, **k: coro.close()):
            self.tree.open_item(item)
        self.assertEqual(self.attached, ["#quiet"])

    def test_a_server_with_no_znc_state_is_unchanged(self):
        self.assertIn("libera - 20ms", self.rows())

