"""Check that a damaged or hand-edited file does not stop the app, and that saves leave a whole file.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import json
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_capabilities import make_client, RudeChatClient
from rudechat4.Util.atomic_write import write_text_atomically_sync

try:
    from rudechat4 import rude_gui
    from rudechat4.GUI import gui_settings
    from rudechat4.GUI.rude_colours import RudeColours
except ImportError as e:  # A GUI dependency is missing.
    rude_gui = RudeColours = None


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def read_text(self, name):
        with open(self.path(name), encoding="utf-8") as f:
            return f.read()

    def read_json(self, name):
        return json.loads(self.read_text(name))

    def write(self, name, text, binary=False):
        with open(self.path(name), "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"})) as f:
            f.write(text)
        return self.path(name)


class AtomicSync(Folder):
    def test_writes_the_text(self):
        write_text_atomically_sync(self.path("a.txt"), "hello")
        self.assertEqual(self.read_text("a.txt"), "hello")

    def test_replaces_a_longer_file_whole(self):
        self.write("a.txt", "x" * 1000)
        write_text_atomically_sync(self.path("a.txt"), "short")
        self.assertEqual(self.read_text("a.txt"), "short")

    def test_a_failed_write_keeps_the_old_file_and_leaves_no_temp_file(self):
        self.write("a.txt", "old")
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                write_text_atomically_sync(self.path("a.txt"), "new")
        self.assertEqual(self.read_text("a.txt"), "old")
        self.assertEqual(os.listdir(self.dir.name), ["a.txt"])


@unittest.skipIf(RudeColours is None, "GUI dependencies are missing")
class ColourFile(Folder):
    def load(self, text=None, binary=False):
        colours = RudeColours.__new__(RudeColours)
        colours.colors_json_path = self.path("nickname_colours.json")
        if text is not None:
            self.write("nickname_colours.json", text, binary)
        colours.load_color_options()
        return colours

    def test_a_good_file_loads(self):
        self.assertEqual(self.load('{"bob": "#ff0000"}').color_options, {"bob": "#ff0000"})

    def test_a_missing_file_is_empty(self):
        self.assertEqual(self.load().color_options, {})

    def test_a_truncated_file_is_empty(self):
        self.assertEqual(self.load('{"bob": "#ff00').color_options, {})

    def test_an_empty_file_is_empty(self):
        self.assertEqual(self.load("").color_options, {})

    def test_bytes_that_are_not_text_are_empty(self):
        self.assertEqual(self.load(b"\xff\xfe\x00\x01", binary=True).color_options, {})

    def test_a_list_is_empty(self):
        self.assertEqual(self.load('["bob"]').color_options, {})

    def test_entries_whose_colour_is_not_text_are_dropped(self):
        self.assertEqual(self.load('{"bob": "#ff0000", "al": 5, "cy": null}').color_options, {"bob": "#ff0000"})

    def test_saving_leaves_a_whole_file(self):
        colours = self.load('{"bob": "#ff0000"}')
        colours.color_options["al"] = "#00ff00"
        colours.save_color_options()
        self.assertEqual(self.read_json("nickname_colours.json"), {"bob": "#ff0000", "al": "#00ff00"})
        self.assertEqual(os.listdir(self.dir.name), ["nickname_colours.json"])


@unittest.skipIf(rude_gui is None, "GUI dependencies are missing")
class GuiConfigFile(Folder):
    def read(self, text=None):
        gui = types.SimpleNamespace()
        if text is not None:
            self.write("gui_config.ini", text)
        with mock.patch.object(gui_settings, "G_CONFIG_DIR", self.dir.name):
            rude_gui.RudeGui.read_config(gui)
        return gui

    def test_good_values_are_read(self):
        gui = self.read("[Entry]\nspellcheck = no\n[Utility]\nminimize_to_tray = false\n")
        self.assertFalse(gui.spellcheck_enabled)
        self.assertFalse(gui.minimize_to_tray)

    def test_a_missing_file_gives_the_defaults(self):
        gui = self.read()
        self.assertTrue(gui.spellcheck_enabled)
        self.assertTrue(gui.minimize_to_tray)

    def test_a_bad_yes_no_value_gives_that_default_only(self):
        gui = self.read("[Entry]\nspellcheck = maybe\n[Utility]\nminimize_to_tray = false\ngenerate_nickname_colors = 7\nturn_logging_on = perhaps\n")
        self.assertTrue(gui.spellcheck_enabled)
        self.assertTrue(gui.generate_nickname_colors)
        self.assertFalse(gui.log_on)
        self.assertFalse(gui.minimize_to_tray)  # A good neighbour is still read.

    def test_a_file_that_does_not_parse_gives_the_defaults(self):
        for text in ("no section header\n", "[Entry]\nspellcheck = no\nspellcheck = yes\n", "[Entry\nx = 1\n"):
            gui = self.read(text)
            self.assertTrue(gui.spellcheck_enabled, text)
            self.assertEqual(gui.window_bg, "#1b1e20", text)

    def test_a_file_that_is_not_text_gives_the_defaults(self):
        self.write("gui_config.ini", b"\xff\xfe\x00[Entry]\n", binary=True)
        gui = types.SimpleNamespace()
        with mock.patch.object(gui_settings, "G_CONFIG_DIR", self.dir.name):
            rude_gui.RudeGui.read_config(gui)
        self.assertTrue(gui.spellcheck_enabled)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class AwayUsersFile(Folder):
    def client(self):
        client = make_client()
        client.server_name = "Example"
        client.nickname = "rude"
        client.away_users_dict = {}
        return client

    def load(self, text=None, binary=False):
        client = self.client()
        if text is not None:
            self.write("Example_away_users.json", text, binary)
        with mock.patch("rudechat4.Client.client_history.G_CONFIG_DIR", self.dir.name):
            client.load_away_users_from_file()
        return client

    def test_a_good_file_loads(self):
        self.assertEqual(self.load('{"bob": "lunch"}').away_users_dict, {"bob": "lunch"})

    def test_our_own_nick_is_dropped(self):
        self.assertEqual(self.load('{"bob": "x", "rude": "y"}').away_users_dict, {"bob": "x"})

    def test_a_missing_file_is_empty(self):
        self.assertEqual(self.load().away_users_dict, {})

    def test_a_truncated_file_does_not_stop_loading(self):
        self.assertEqual(self.load('{"bob": "lun').away_users_dict, {})

    def test_an_empty_file_does_not_stop_loading(self):
        self.assertEqual(self.load("").away_users_dict, {})

    def test_bytes_that_are_not_text_do_not_stop_loading(self):
        self.assertEqual(self.load(b"\xff\xfe\x00", binary=True).away_users_dict, {})

    def test_a_list_does_not_stop_loading(self):
        self.assertEqual(self.load('["bob"]').away_users_dict, {})

    def test_a_message_that_is_not_text_becomes_empty(self):
        self.assertEqual(self.load('{"bob": null, "al": 3}').away_users_dict, {"bob": "", "al": ""})

    def test_saving_leaves_a_whole_file(self):
        client = self.client()
        client.away_users_dict = {"bob": "lunch"}
        with mock.patch("rudechat4.Client.client_history.G_CONFIG_DIR", self.dir.name):
            client.save_away_users_to_file()
            client.away_users_dict = {}
            client.save_away_users_to_file()
        self.assertEqual(self.read_json("Example_away_users.json"), {})
        self.assertEqual(os.listdir(self.dir.name), ["Example_away_users.json"])

    def test_a_save_that_cannot_write_does_not_raise(self):
        client = self.client()
        with mock.patch("rudechat4.Client.client_history.G_CONFIG_DIR", os.path.join(self.dir.name, "missing")):
            client.save_away_users_to_file()


if __name__ == "__main__":
    unittest.main()
