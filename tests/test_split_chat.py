"""Split chat: a channel in a pane beside the main chat. No window is shown on screen.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import (QApplication, QComboBox, QFrame, QLabel, QLineEdit, QListWidget, QSplitter, QVBoxLayout, QWidget)
    from rudechat4.GUI.gui_users import UserListMixin
    from rudechat4.GUI.gui_windows import WindowsMixin
    from rudechat4.GUI.rude_popout import RudePopout
    from test_capabilities import RudeChatClient
    IMPORT_ERROR = None
except ImportError as error:
    IMPORT_ERROR = error


def fake_gui(**extra):
    gui = mock.MagicMock(log_on=False, spellcheck_enabled=False, spellcheck_language="en", url_color="#ffffff",
                         format_bar_enabled=False, format_preview_enabled=True, side_pane_place="right", show_topic=True,
                         popout_width=0, emoji_autocomplete_enabled=False, entry_fg="#ffffff", entry_bg="#000000",
                         shortcut_keys={}, **extra)
    for area in ("window", "chat", "entry", "list"):
        setattr(gui, f"{area}_font_family", "Courier")
        setattr(gui, f"{area}_font_size", 12)
    return gui


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Pane(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.columns = QSplitter(Qt.Orientation.Horizontal)
        self.columns.addWidget(QWidget())  # The main chat
        self.gui = fake_gui()
        self.gui.pop_out_windows = {}
        self.gui.chat_columns = self.columns
        self.gui.irc_client = mock.MagicMock(server_name="Net", casefold=str.lower, current_channel=None)
        self.gui.app_size = [800, 600]
        # The real methods, on a stand-in for the main window
        for name in ("open_pop_out_window", "open_split_pane", "split_panes", "close_split_panes", "append_to_pop_out_dict",
                     "remove_from_pop_out_dict", "rename_pop_out"):
            setattr(self.gui, name, types.MethodType(getattr(WindowsMixin, name), self.gui))
        self.gui.popped_out_channels = {}
        self.addCleanup(self.columns.deleteLater)

    def open(self, channel="#b"):
        with mock.patch("rudechat4.GUI.gui_windows.RudePopout", self.popout_class):
            self.gui.open_split_pane(channel)
        self.app.processEvents()
        return self.gui.pop_out_windows[("Net", channel)]

    @property
    def popout_class(self):
        gui = self.gui

        class Pane(RudePopout):
            def __init__(self):
                super().__init__()
                self.parentGui = gui
        return Pane

    def test_a_pane_sits_beside_the_main_chat_with_a_title_and_close_button(self):
        window, ui = self.open()
        self.assertEqual(self.columns.count(), 2)
        self.assertIs(self.columns.widget(1), window)
        self.assertTrue(ui.docked)
        self.assertEqual(ui.dock_title.text(), "#b (Net)")
        self.assertTrue(ui.side_pane.isHidden())  # No user list: the chat gets the room

    def test_a_pane_keeps_its_user_list_hidden_when_the_layout_changes(self):
        window, ui = self.open()
        self.gui.side_pane_place = "left"
        ui.apply_layout()
        self.assertTrue(ui.side_pane.isHidden())

    def test_a_pane_has_no_margin_and_its_entry_has_no_frame_like_the_main_window(self):
        window, ui = self.open()
        margins = ui.horizontalLayout.contentsMargins()
        self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()), (0, 0, 0, 0))
        self.assertEqual(ui.input.frameShape(), QFrame.Shape.NoFrame)

    def test_the_name_and_close_button_share_the_topic_row(self):
        window, ui = self.open()
        self.assertIs(ui.dock_title.parentWidget(), ui.topic_label.parentWidget())
        self.assertEqual(ui.dock_close.height(), ui.topic_label.fontMetrics().height())

    def test_the_close_button_takes_the_pane_out(self):
        window, ui = self.open()
        ui.dock_close.click()
        self.app.processEvents()
        self.assertEqual(self.columns.count(), 1)

    def test_closing_a_pane_does_not_move_the_main_view(self):
        window, ui = self.open()
        self.gui.irc_client = ui.irc_client = mock.MagicMock(server_name="Net", casefold=str.lower, current_channel=None)
        self.gui.pop_out_return.reset_mock()
        ui.dock_close.click()
        self.gui.pop_out_return.assert_not_called()

    def test_opening_a_pane_keeps_the_main_view_unless_it_took_that_channel(self):
        self.gui.irc_client.current_channel = "#a"
        self.open("#b")
        self.gui.force_click.assert_not_called()
        self.gui.irc_client.current_channel = "#C"
        self.open("#c")
        self.gui.force_click.assert_called_once()

    def test_closing_a_floating_pop_out_still_returns_the_channel(self):
        window = QWidget()
        ui = RudePopout()
        ui.parentGui, ui.form, ui.channel, ui.server_name = self.gui, window, "#f", "Net"
        ui.irc_client = self.gui.irc_client
        self.gui.pop_out_windows[("Net", "#f")] = [window, ui]
        ui.pop_in_window()
        self.gui.pop_out_return.assert_called_once_with("#f")

    def test_several_panes_sit_side_by_side(self):
        self.open("#b")
        self.open("#c")
        self.assertEqual(self.columns.count(), 3)
        self.assertEqual([channel for channel, _w, _u in self.gui.split_panes("Net")], ["#b", "#c"])

    def test_a_floating_pop_out_is_not_a_pane(self):
        window = QWidget()
        ui = RudePopout()
        self.gui.pop_out_windows[("Net", "#floating")] = [window, ui]
        self.assertEqual(self.gui.split_panes(), [])

    def test_close_split_panes_closes_one_or_all_of_this_server(self):
        self.open("#b")
        self.open("#c")
        self.assertEqual(self.gui.close_split_panes("#B"), 1)
        self.app.processEvents()
        self.assertEqual(self.columns.count(), 2)
        self.assertEqual(self.gui.close_split_panes(), 1)
        self.app.processEvents()
        self.assertEqual(self.columns.count(), 1)
        self.assertEqual(self.gui.close_split_panes(), 0)

    def test_a_renamed_chat_renames_its_pane(self):
        window, ui = self.open("bob")
        self.gui.rename_pop_out("Net", "bob", "robert")
        self.assertEqual(ui.dock_title.text(), "robert (Net)")
        self.assertEqual(window.windowTitle(), "robert (Net)")

    def test_a_panes_user_list_acts_through_the_main_window_for_its_own_server(self):
        window, ui = self.open()
        self.assertIs(ui.user_list.gui, self.gui)  # Not the pane's own widget, which can't open anything
        self.assertIs(ui.user_list.irc_client, ui.irc_client)
        ui.irc_client.mode_values = ["@"]
        ui.user_list.addItem("@bob")
        ui.user_list.setCurrentRow(ui.user_list.count() - 1)
        self.gui.open_user_info = mock.Mock()
        self.gui.irc_client = mock.MagicMock()  # Another server is on screen
        ui.user_list.open_user_data_window()
        self.gui.open_user_info.assert_called_once_with("bob", ui.irc_client)


@unittest.skipIf(IMPORT_ERROR is not None, "GUI dependencies are missing")
class SideUserList(unittest.TestCase):
    """The side pane lists the users of whichever chat has the focus: the main one or a split pane."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        window = QWidget()
        self.addCleanup(window.deleteLater)
        layout = QVBoxLayout(window)
        gui = self.gui = types.SimpleNamespace(listed_pane=None, user_selector_list=QListWidget(),
                                               chat_columns=QSplitter(), channel_selector_list=QListWidget(),
                                               server_tree=QListWidget(), server_selector_box=QComboBox(),
                                               update_users_label=mock.Mock())
        layout.addWidget(gui.user_selector_list)
        self.entry = QLineEdit()
        gui.chat_columns.addWidget(self.entry)  # The main chat
        pane = QWidget()
        gui.chat_columns.addWidget(pane)
        self.ui = types.SimpleNamespace(form=pane, user_list=QListWidget(), users_selector=QVBoxLayout())
        self.ui.users_selector.addWidget(QLabel())
        self.ui.users_selector.addWidget(self.ui.user_list)
        QWidget(pane).setLayout(self.ui.users_selector)
        self.pane_entry = QLineEdit(pane)
        gui.split_panes = lambda: [("#b", pane, self.ui)]
        for name in ("follow_focus", "show_users_of"):
            setattr(gui, name, types.MethodType(getattr(UserListMixin, name), gui))
        self.side = layout

    def shown(self):
        return [self.side.itemAt(i).widget() for i in range(self.side.count())
                if not self.side.itemAt(i).widget().isHidden()]

    def test_focus_in_a_pane_lists_its_users(self):
        self.gui.follow_focus(None, self.pane_entry)
        self.assertEqual(self.shown(), [self.ui.user_list])
        self.gui.update_users_label.assert_called_once()

    def test_focus_back_in_the_main_chat_or_the_channel_list_restores_the_main_list(self):
        for widget in (self.entry, self.gui.channel_selector_list):
            self.gui.follow_focus(None, self.pane_entry)
            self.gui.follow_focus(None, widget)
            self.assertEqual(self.shown(), [self.gui.user_selector_list])
            self.assertIs(self.ui.users_selector.itemAt(1).widget(), self.ui.user_list)  # Back in its pane

    def test_focus_on_the_list_itself_or_nowhere_changes_nothing(self):
        self.gui.follow_focus(None, self.pane_entry)
        self.gui.follow_focus(self.pane_entry, self.ui.user_list)
        self.gui.follow_focus(self.ui.user_list, None)
        self.assertEqual(self.shown(), [self.ui.user_list])


@unittest.skipIf(IMPORT_ERROR is not None or RudeChatClient is None, "GUI dependencies are missing")
class Whois(unittest.TestCase):
    def setUp(self):
        self.client = client = RudeChatClient.__new__(RudeChatClient)
        client.casemapping = "rfc1459"
        client.whois_requested = set()
        self.pane = mock.Mock()
        client.gui = types.SimpleNamespace(pop_out_windows={("Net", "#a"): [None, self.pane]})

    def test_the_reply_is_shown_once_in_the_pane_that_asked(self):
        self.client.note_whois_request("Bob", self.pane)
        self.client.show_whois_to_asker("bob", "WHOIS for bob:\n")
        self.client.show_whois_to_asker("bob", "WHOIS for bob:\n")
        self.pane.insert_text.assert_called_once_with("WHOIS for bob:")

    def test_a_pane_closed_before_the_reply_is_left_alone(self):
        self.client.note_whois_request("bob", self.pane)
        self.client.gui.pop_out_windows.clear()
        self.client.show_whois_to_asker("bob", "reply")
        self.pane.insert_text.assert_not_called()

    def test_asking_again_from_the_main_window_forgets_the_pane(self):
        self.client.note_whois_request("bob", self.pane)
        self.client.note_whois_request("bob")
        self.client.show_whois_to_asker("bob", "reply")
        self.pane.insert_text.assert_not_called()


@unittest.skipIf(IMPORT_ERROR is not None or RudeChatClient is None, "GUI dependencies are missing")
class Commands(unittest.TestCase):
    def client(self):
        client = RudeChatClient.__new__(RudeChatClient)
        client.casemapping = "rfc1459"
        client.server_name = "Net"
        client.joined_channels = ["#a", "bob"]
        client.shown = []
        client.show_text = client.shown.append
        client.gui = types.SimpleNamespace(irc_client=client, pop_out_windows={}, opened=[], closed=[])
        client.gui.open_split_pane = client.gui.opened.append
        client.gui.close_split_panes = lambda name=None: (client.gui.closed.append(name), 1)[1]
        return client

    def test_split_opens_a_joined_channel_in_any_spelling(self):
        client = self.client()
        client.cmd_split(["split", "#A"])
        self.assertEqual(client.gui.opened, ["#a"])

    def test_split_refuses_a_channel_you_are_not_in(self):
        client = self.client()
        client.cmd_split(["split", "#zzz"])
        self.assertEqual(client.gui.opened, [])
        self.assertIn("not in #zzz", client.shown[0])

    def test_split_needs_a_name_and_an_unused_channel(self):
        client = self.client()
        client.cmd_split(["split"])
        self.assertIn("Usage", client.shown[0])
        client.gui.pop_out_windows[("Net", "#a")] = object()
        client.cmd_split(["split", "#a"])
        self.assertIn("already", client.shown[1])
        self.assertEqual(client.gui.opened, [])

    def test_split_waits_for_its_server_to_be_on_screen(self):
        client = self.client()
        client.gui.irc_client = object()
        client.cmd_split(["split", "#a"])
        self.assertEqual(client.gui.opened, [])

    def test_unsplit_closes_one_or_all(self):
        client = self.client()
        client.cmd_unsplit(["unsplit", "#a"])
        client.cmd_unsplit(["unsplit"])
        self.assertEqual(client.gui.closed, ["#a", None])

    def test_unsplit_with_nothing_open_says_so(self):
        client = self.client()
        client.gui.close_split_panes = lambda name=None: 0
        client.cmd_unsplit(["unsplit"])
        self.assertIn("no pane", client.shown[0])


if __name__ == "__main__":
    unittest.main()
