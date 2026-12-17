"""The side pane keeps the width the user set, whatever nicknames, channels or servers are listed."""
import configparser
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtWidgets import (
        QApplication, QComboBox, QGridLayout, QLabel, QMainWindow, QVBoxLayout, QWidget,
    )
    from rudechat4.Components.rude_channel_list_widget import RudeChannelListWidget
    from rudechat4.Components.rude_server_tree import RudeServerTree
    from rudechat4.Components.rude_splitter import RudeSplitter
    from rudechat4.Components.rude_user_list_widget import RudeUserListWidget
    from rudechat4.GUI.gui_layout import LayoutMixin
    from rudechat4.GUI.gui_settings import GuiSettingsMixin
    from rudechat4.Util import config_store
    from settings_helper import save, temporary_settings
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Splitter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def splitter(self, orientation, **held):
        splitter = RudeSplitter(orientation, **held)
        splitter.addWidget(QWidget())
        splitter.addWidget(QWidget())
        splitter.resize(800, 800)
        splitter.show()
        self.app.processEvents()
        self.addCleanup(splitter.close)
        return splitter

    def resize(self, splitter, size):
        splitter.resize(size, size)
        self.app.processEvents()
        return splitter.sizes()

    def test_the_held_pane_keeps_its_size_through_window_resizes(self):
        splitter = self.splitter(Qt.Orientation.Horizontal, pixels=150)
        for size in (1200, 400, 800):
            self.assertEqual(self.resize(splitter, size)[1], 150)

    def test_a_drag_is_remembered(self):
        splitter = self.splitter(Qt.Orientation.Horizontal, pixels=150)
        seen = []
        splitter.dragged.connect(lambda: seen.append(splitter.pixels))
        splitter.moveSplitter(500, 1)
        self.assertEqual(seen, [splitter.sizes()[1]])
        self.assertEqual(self.resize(splitter, 1000)[1], seen[0])

    def test_a_share_grows_with_the_window(self):
        splitter = self.splitter(Qt.Orientation.Vertical, share=0.25)
        first, second = self.resize(splitter, 1000)
        self.assertAlmostEqual(first / (first + second), 0.25, delta=0.01)

    def test_names_do_not_resize_the_pane_and_a_pop_out_list_stays_fixed(self):
        users = RudeUserListWidget(fixed_width=False)
        splitter = RudeSplitter(Qt.Orientation.Horizontal, pixels=150)
        splitter.addWidget(QWidget())
        splitter.addWidget(users)
        splitter.resize(800, 300)
        splitter.show()
        self.addCleanup(splitter.close)
        users.addItem("a_very_long_nickname_indeed_" * 3)
        self.app.processEvents()
        self.assertEqual(splitter.sizes()[1], 150)
        pinned = RudeUserListWidget()
        self.assertEqual(pinned.maximumWidth(), pinned.list_width())


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class SavedSizes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def read(self, text):
        temporary_settings(self)
        save(config_store.APP, text)
        gui = type("Reader", (GuiSettingsMixin,), {})()
        gui.read_config()
        return gui

    def test_sizes_are_saved_and_read_back(self):
        temporary_settings(self)
        gui = type("Saver", (LayoutMixin,), {})()
        gui.side_width, gui.left_width, gui.popout_width, gui.users_percent = 222, 0, 0, 70
        gui.save_pane_sizes()
        config = config_store.read_app_settings()
        self.assertEqual((config.get("Layout", "side_width"), config.get("Layout", "users_percent")), ("222", "70"))

    def test_missing_or_bad_sizes_give_the_defaults(self):
        for text in ("[Chat]\n", "[Layout]\nside_width = wide\nusers_percent = -4\n"):
            with self.subTest(text=text):
                gui = self.read(text)
                self.assertEqual((gui.side_width, gui.users_percent), (0, 50))


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Presets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        gui = type("Window", (LayoutMixin,), {})()
        gui.side_splitter = RudeSplitter(Qt.Orientation.Horizontal, pixels=150)
        gui.lists_splitter = RudeSplitter(Qt.Orientation.Vertical)
        gui.side_pane, gui.left_pane, gui.chat = QWidget(), QWidget(), QWidget()
        gui.side_layout, gui.left_layout = QVBoxLayout(gui.side_pane), QVBoxLayout(gui.left_pane)
        gui.side_layout.addWidget(gui.lists_splitter, 1)
        gui.server_selector_box, gui.topic_label, gui.id_label = QComboBox(), QLabel(), QLabel()
        gui.list_panes = {"users": QWidget(), "channels": QWidget()}
        for pane in gui.list_panes.values():
            gui.lists_splitter.addWidget(pane)
        gui.chat_box = QWidget()
        gui.chat_layout = QVBoxLayout(gui.chat)
        gui.chat_layout.addWidget(gui.chat_box, 1)
        gui.channels_layout = QVBoxLayout(gui.list_panes["channels"])
        gui.channels_layout.setContentsMargins(0, 0, 0, 0)  # As in the window
        gui.channel_selector_list = RudeChannelListWidget()
        gui.channel_selector_list.addItems(["#a", "#b"])
        gui.channels_layout.addWidget(gui.channel_selector_list)
        gui.channel_list_place = "side"
        gui.server_tree = RudeServerTree(None)
        gui.server_tree.gui = gui
        gui.channels_layout.addWidget(gui.server_tree)
        gui.side_splitter.addWidget(gui.chat)
        gui.side_splitter.addWidget(gui.side_pane)
        gui.outer_splitter = RudeSplitter(Qt.Orientation.Horizontal, pixels=120)
        gui.outer_splitter.held = 0
        gui.outer_splitter.addWidget(gui.left_pane)
        gui.outer_splitter.addWidget(gui.side_splitter)
        holder = QWidget()
        layout = QVBoxLayout(holder)
        for widget in (gui.topic_label, gui.id_label):
            layout.addWidget(widget)
        layout.addWidget(gui.outer_splitter, 1)
        gui.master = QMainWindow()
        gui.master.menuBar().setNativeMenuBar(False)
        gui.master.menuBar().addMenu("Config")
        gui.master.setCentralWidget(holder)
        gui.shortcut_keys = {"open_gui_config": "Ctrl+W"}
        gui.side_pane_place, gui.last_side_pane, gui.top_list, gui.users_percent = "right", "right", "users", 70
        gui.show_topic = gui.show_nick_label = gui.show_menu_bar = True
        gui.master.resize(900, 800)
        gui.master.show()
        self.addCleanup(gui.master.close)
        gui.apply_layout()
        self.app.processEvents()
        return gui

    def apply(self, gui, place, top):
        gui.side_pane_place, gui.top_list = place, top
        gui.apply_layout()
        self.app.processEvents()

    def test_the_side_pane_moves_hides_and_comes_back_at_its_width(self):
        gui = self.window()
        for place in ("left", "hidden", "left", "right", "hidden", "right"):
            with self.subTest(place=place):
                self.apply(gui, place, "users")
                self.assertEqual(gui.side_pane.isVisible(), place != "hidden")
                if place != "hidden":
                    self.assertEqual(gui.side_splitter.indexOf(gui.side_pane), 0 if place == "left" else 1)
                    self.assertEqual(gui.side_pane.width(), 150)

    def test_either_list_can_be_on_top_and_each_keeps_its_share(self):
        gui = self.window()
        users, channels = gui.list_panes["users"], gui.list_panes["channels"]
        for top in ("users", "channels", "users"):
            with self.subTest(top=top):
                self.apply(gui, "right", top)
                self.assertEqual(gui.lists_splitter.widget(0), gui.list_panes[top])
                self.assertAlmostEqual(users.height() / (users.height() + channels.height()), 0.7, delta=0.01)

    def test_a_drag_on_the_left_or_with_channels_on_top_is_read_the_right_way_round(self):
        gui = self.window()
        gui.layout_save_timer = type("Timer", (), {"start": lambda self: None})()
        self.apply(gui, "left", "channels")
        gui.side_splitter.dragged.connect(gui.side_dragged)
        gui.lists_splitter.dragged.connect(gui.lists_dragged)
        gui.side_splitter.moveSplitter(250, 1)
        self.assertEqual(gui.side_width, gui.side_pane.width())
        gui.lists_splitter.moveSplitter(200, 1)
        users, channels = gui.list_panes["users"], gui.list_panes["channels"]
        self.assertAlmostEqual(gui.users_percent / 100, users.height() / (users.height() + channels.height()), delta=0.01)

    def test_split_puts_channels_and_the_server_on_the_left_and_users_on_the_right(self):
        gui = self.window()
        channels, users = gui.list_panes["channels"], gui.list_panes["users"]
        for place in ("split", "right", "split", "hidden", "split", "left"):
            with self.subTest(place=place):
                self.apply(gui, place, "users")
                split = place == "split"
                self.assertEqual(gui.left_pane.isVisible(), split)
                self.assertEqual(channels.parentWidget(), gui.left_pane if split else gui.lists_splitter)
                self.assertEqual(gui.server_selector_box.parentWidget(), gui.left_pane if split else gui.side_pane)
                self.assertEqual(channels.isVisible(), place != "hidden")
                self.assertEqual(users.isVisible(), place != "hidden")
                if split:
                    self.assertEqual(gui.left_pane.width(), 120)
                    self.assertEqual(gui.side_pane.width(), 150)
                    self.assertLess(channels.mapTo(gui.master, QPoint()).x(), users.mapTo(gui.master, QPoint()).x())

    def test_the_shortcut_hides_the_lists_and_brings_them_back_where_they_were(self):
        temporary_settings(self)
        gui = self.window()
        self.apply(gui, "split", "users")
        for expected in ("hidden", "split", "hidden"):
            gui.toggle_side_pane()
            self.assertEqual(gui.side_pane_place, expected)
            self.assertEqual(config_store.read_app_settings().get("Layout", "side_pane"), expected)
        self.assertEqual(config_store.read_app_settings().get("Layout", "last_side_pane"), "split")

    def test_the_topic_label_and_menu_bar_can_be_hidden(self):
        gui = self.window()
        gui.show_topic = gui.show_nick_label = gui.show_menu_bar = False
        gui.apply_layout()
        for widget in (gui.topic_label, gui.id_label, gui.master.menuBar()):
            self.assertFalse(widget.isVisible())
        gui.shortcut_keys = {"open_gui_config": ""}  # Nothing else would open the settings
        gui.apply_layout()
        self.assertTrue(gui.master.menuBar().isVisible())

    def test_channel_tabs_sit_above_or_below_the_chat_and_go_back(self):
        gui = self.window()
        channels, tabs = gui.list_panes["channels"], gui.channel_selector_list
        for place, side in (("above", "right"), ("below", "split"), ("above", "hidden"), ("side", "split"),
                            ("below", "left"), ("side", "right")):
            with self.subTest(place=place, side=side):
                gui.channel_list_place = place
                self.apply(gui, side, "channels")
                if place == "side":
                    self.assertEqual(tabs.parentWidget(), channels)
                    self.assertTrue(channels.isVisible())
                    self.assertGreater(tabs.maximumHeight(), 1000)
                    continue
                self.assertEqual(tabs.parentWidget(), gui.chat)
                self.assertTrue(tabs.isVisible())  # Also with the side pane hidden
                self.assertFalse(channels.isVisible())
                self.assertFalse(gui.left_pane.isVisible())
                self.assertEqual(gui.chat_layout.indexOf(tabs) < gui.chat_layout.indexOf(gui.chat_box), place == "above")
                self.assertLess(tabs.height(), 60)
                first, second = tabs.visualItemRect(tabs.item(0)), tabs.visualItemRect(tabs.item(1))
                self.assertEqual(first.y(), second.y())
                self.assertGreater(second.x(), first.x())

    def test_tabs_that_do_not_fit_get_a_scroll_bar_below_them(self):
        gui = self.window()
        tabs = gui.channel_selector_list
        gui.channel_list_place = "above"
        self.apply(gui, "right", "users")
        bar, short = tabs.horizontalScrollBar(), tabs.height()
        self.assertFalse(bar.isVisible())
        tabs.addItems([f"#channel{number}" for number in range(60)])
        for _ in range(3):
            self.app.processEvents()
        self.assertTrue(bar.isVisible())
        self.assertGreater(tabs.height(), short)
        self.assertLessEqual(tabs.visualItemRect(tabs.item(0)).bottom(), tabs.viewport().height())
        tabs.clear()
        tabs.addItem("#a")
        for _ in range(3):
            self.app.processEvents()
        self.assertFalse(bar.isVisible())
        self.assertEqual(tabs.height(), short)

    def test_the_tree_stands_in_for_the_list_and_the_drop_down(self):
        gui = self.window()
        for place in ("tree", "above", "tree", "side"):
            with self.subTest(place=place):
                gui.channel_list_place = place
                self.apply(gui, "right", "users")
                tree = place == "tree"
                self.assertEqual(gui.server_tree.isVisible(), tree)
                self.assertEqual(gui.server_tree.timer.isActive(), tree)
                self.assertEqual(gui.server_selector_box.isVisible(), not tree)
                self.assertEqual(gui.channel_selector_list.isVisible(), not tree)


if __name__ == "__main__":
    unittest.main()
