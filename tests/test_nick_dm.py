"""Check what happens to a private chat when the other user changes nickname. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import types
import unittest

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient

try:
    from rudechat4.rude_gui import RudeGui
except ImportError:
    RudeGui = None


def make_client(**settings):
    client = base_client(**settings)
    client.server = "irc.example.net"
    client.dm_list = ["bob"]
    client.joined_channels = ["#chan", "bob"]
    client.cap_who_for_chan = ["bob"]
    client.highlighted_channels = {"Example": {"bob": "#ff0000"}}
    client.channel_messages = {"irc.example.net": {"bob": ["hi\n"], "#chan": []}}
    client.current_channel = "#chan"
    client.saves = []
    client.redraws = []

    class Loop:
        def create_task(self, coro):
            client.saves.append(list(client.dm_list))
            coro.close()

    client.loop = Loop()
    client.update_gui_channel_list = lambda: client.redraws.append(1)
    client.mentions = {}
    client.show_join_part_quit_nick = False
    client.gui.irc_client = None   # Not the server on screen
    client.gui.renames = []
    client.gui.rename_pop_out = lambda server, old, new: client.gui.renames.append((server, old, new))
    return client


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class DmRename(unittest.TestCase):
    def test_the_tab_the_history_and_the_marks_move(self):
        client = make_client()
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.dm_list, ["robert"])
        self.assertEqual(client.joined_channels, ["#chan", "robert"])
        self.assertEqual(client.cap_who_for_chan, ["robert"])
        self.assertEqual(client.channel_messages["irc.example.net"], {"robert": ["hi\n"], "#chan": []})
        self.assertEqual(client.highlighted_channels, {"Example": {"robert": "#ff0000"}})

    def test_the_open_dms_file_is_saved_with_the_new_name(self):
        client = make_client()
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.saves, [["robert"]])

    def test_the_pop_out_is_renamed(self):
        client = make_client()
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.gui.renames, [("Example", "bob", "robert")])

    def test_a_dm_that_is_only_in_dm_list_does_not_raise_or_stop(self):
        client = make_client()
        client.joined_channels = ["#chan"]
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.dm_list, ["robert"])
        self.assertEqual(client.joined_channels, ["#chan", "robert"])
        self.assertEqual(client.saves, [["robert"]])

    def test_a_user_with_no_chat_changes_nothing(self):
        client = make_client()
        client.prtcl_NICK_dm_helper("carol2", "carol")
        self.assertEqual(client.dm_list, ["bob"])
        self.assertEqual(client.saves, [])
        self.assertEqual(client.redraws, [])
        self.assertEqual(client.gui.renames, [])

    def test_the_open_tab_follows_the_user(self):
        client = make_client()
        client.current_channel = "bob"
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.current_channel, "robert")

    def test_what_is_kept_about_the_chat_moves_with_it(self):
        client = make_client()
        client.show_join_part_quit_nick = True
        client.mentions = {"bob": ["mentioned"]}
        client.recent_messages["bob"] = [{"msgid": "1", "nick": "bob", "text": "hi", "line": "hi\n"}]
        client.history_floor["bob"] = 5.0
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.mentions, {"robert": ["mentioned"]})
        self.assertEqual(client.find_message("robert", nick="robert")["msgid"], "1")
        self.assertEqual(client.history_floor, {"robert": 5.0})
        self.assertIn("bob has changed their nickname to robert", client.history_for("robert")[-1])

    def test_a_change_of_case_only_renames_the_tab(self):
        client = make_client()
        client.prtcl_NICK_dm_helper("BOB", "bob")
        self.assertEqual(client.dm_list, ["BOB"])
        self.assertEqual(client.joined_channels, ["#chan", "BOB"])

    def test_the_old_name_in_another_case_still_finds_the_tab(self):
        client = make_client()
        client.prtcl_NICK_dm_helper("robert", "BOB")
        self.assertEqual(client.dm_list, ["robert"])

    def test_two_chats_that_become_one_are_merged_without_a_duplicate(self):
        client = make_client()
        client.dm_list = ["bob", "robert"]
        client.joined_channels = ["#chan", "bob", "robert"]
        client.channel_messages["irc.example.net"]["robert"] = ["later\n"]
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.dm_list, ["robert"])
        self.assertEqual(client.joined_channels, ["#chan", "robert"])
        self.assertEqual(client.channel_messages["irc.example.net"]["robert"], ["hi\n", "later\n"])
        self.assertNotIn("bob", client.channel_messages["irc.example.net"])

    def test_it_asks_for_a_redraw_which_does_nothing_for_a_background_server(self):
        client = make_client()
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.redraws, [1])

    def test_a_channel_list_widget_is_never_touched_directly(self):
        client = make_client()
        client.gui.channel_selector_list = None  # Any use of it would raise and be logged, leaving the lists unchanged
        client.prtcl_NICK_dm_helper("robert", "bob")
        self.assertEqual(client.dm_list, ["robert"])

    def test_the_full_nick_line_moves_the_chat(self):
        client = make_client()
        client.channel_users = {}
        client.update_nickname_colors = lambda *args, **kwargs: None
        client.show_join_part_quit_nick = False
        client.server_name = "Example"
        asyncio.run(client.prtcl_NICK(irctokens.tokenise(":bob!u@h NICK :robert")))
        self.assertEqual(client.dm_list, ["robert"])


@unittest.skipIf(RudeGui is None, "RudeGui could not be imported")
class PopOutRename(unittest.TestCase):
    def gui(self):
        titles = []
        widget = types.SimpleNamespace(setWindowTitle=titles.append)
        ui = types.SimpleNamespace(channel="bob", user_list=types.SimpleNamespace(), redraw=lambda: None,
                                   topic_label=types.SimpleNamespace(setText=lambda text, **_: None))
        gui = types.SimpleNamespace(
            pop_out_windows={("Example", "bob"): [widget, ui], ("Other", "bob"): ["w2", types.SimpleNamespace(channel="bob")]},
            popped_out_channels={"Example": ["bob", "#chan"], "Other": ["bob"]})
        return gui, ui, titles

    def test_the_window_key_the_list_and_the_title_follow(self):
        gui, ui, titles = self.gui()
        RudeGui.rename_pop_out(gui, "Example", "bob", "robert")
        self.assertIn(("Example", "robert"), gui.pop_out_windows)
        self.assertNotIn(("Example", "bob"), gui.pop_out_windows)
        self.assertEqual(gui.popped_out_channels["Example"], ["robert", "#chan"])
        self.assertEqual(ui.channel, "robert")
        self.assertEqual(titles, ["robert (Example)"])

    def test_another_server_with_the_same_nick_is_left_alone(self):
        gui, ui, titles = self.gui()
        RudeGui.rename_pop_out(gui, "Example", "bob", "robert")
        self.assertIn(("Other", "bob"), gui.pop_out_windows)
        self.assertEqual(gui.popped_out_channels["Other"], ["bob"])

    def test_no_window_changes_nothing(self):
        gui, ui, titles = self.gui()
        RudeGui.rename_pop_out(gui, "Example", "carol", "carol2")
        self.assertEqual(titles, [])
        self.assertEqual(len(gui.pop_out_windows), 2)

    def test_a_window_for_the_new_name_already_open_keeps_both(self):
        gui, ui, titles = self.gui()
        gui.pop_out_windows[("Example", "robert")] = ["w3", types.SimpleNamespace(channel="robert", redraw=lambda: None)]
        RudeGui.rename_pop_out(gui, "Example", "bob", "robert")
        self.assertIn(("Example", "bob"), gui.pop_out_windows)
        self.assertEqual(titles, [])


if __name__ == "__main__":
    unittest.main()
