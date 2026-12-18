"""The settings file: what is stored, what survives damage, and converting the files of earlier versions."""
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from rudechat4.Util import config_store
    from settings_helper import save, temporary_settings
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e

SOURCE = Path(__file__).resolve().parent.parent / "src" / "rudechat4"
DEFAULTS = SOURCE / "DefaultConfig"


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Base(unittest.TestCase):
    def setUp(self):
        self.folder = temporary_settings(self)

    def path(self, *names):
        return os.path.join(self.folder, *names)

    def write(self, name, text, encoding="utf-8"):
        with open(self.path(name), "w", encoding=encoding) as handle:
            handle.write(text)

    def raw(self, name="settings.json"):
        with open(self.path(name), encoding="utf-8") as handle:
            return json.load(handle)


class Stored(Base):
    def test_values_keep_their_types_in_the_file_and_come_back_as_written(self):
        save("a", "[IRC]\nport = 6697\nssl_enabled = True\nnickname = True\nserver_password = 0123\n")
        stored = self.raw()["servers"]["a"]
        self.assertEqual(stored, {"port": 6697, "ssl_enabled": True, "nickname": "True", "server_password": "0123"})
        read = config_store.read_file("a")
        self.assertEqual(dict(read.items("IRC")), {"port": "6697", "ssl_enabled": "True", "nickname": "True",
                                                    "server_password": "0123"})

    def test_spaces_around_a_value_are_dropped(self):
        # Such as a file saved before they were trimmed, or edited by hand.
        self.write("settings.json", json.dumps({"version": 1, "app": {"Entry": {"format_bar": " true "}},
                                                "servers": {"a": {"server": "irc.example.net ", "nickname": " me"}}}))
        read = config_store.read_file("a")
        self.assertEqual((read.get("IRC", "server"), read.get("IRC", "nickname")), ("irc.example.net", "me"))
        self.assertEqual(config_store.read_app_settings().get("Entry", "format_bar"), "true")

    def test_a_list_written_by_hand_reads_as_comma_separated_text(self):
        self.write("settings.json", json.dumps({"version": 1, "app": {},
                                                "servers": {"a": {"auto_join_channels": ["#a", " #b "]}}}))
        self.assertEqual(config_store.read_file("a").get("IRC", "auto_join_channels"), "#a,#b")

    def test_server_settings_have_the_defaults_under_them(self):
        save("a", "[IRC]\nnickname = me\n")
        read = config_store.read_server_settings("a")
        self.assertEqual(read.get("IRC", "nickname"), "me")
        self.assertEqual(read.get("IRC", "send_burst"), config_store.server_default("send_burst"))
        self.assertFalse(read.has_option("IRC", "server"))  # Never inherited

    def test_servers_are_listed_in_order_and_found_in_any_capitals(self):
        save("b", "[IRC]\n")
        save("A", "[IRC]\n")
        self.assertEqual(config_store.server_names(), ["A", "b"])
        self.assertEqual(config_store.find_server("a"), "A")
        self.assertIsNone(config_store.find_server("c"))

    def test_the_backup_holds_the_settings_before_the_last_change(self):
        save("a", "[IRC]\nnickname = one\n")
        save("a", "[IRC]\nnickname = two\n")
        self.assertEqual(self.raw("settings.json.bak")["servers"]["a"]["nickname"], "one")

    def test_nickname_colours_do_not_push_the_settings_out_of_the_backup(self):
        save("a", "[IRC]\nnickname = one\n")
        save("a", "[IRC]\nnickname = two\n")
        config_store.write_nickname_colors({"x": "#111111"})
        config_store.write_nickname_colors({"x": "#222222"}, backup=True)
        self.assertEqual(self.raw("settings.json.bak")["servers"]["a"]["nickname"], "one")
        self.assertEqual(config_store.read_nickname_colors(), {"x": "#111111"})
        self.assertEqual(config_store.read_nickname_colors(backup=True), {"x": "#222222"})

    def test_a_broken_file_is_reported_and_never_overwritten(self):
        self.write("settings.json", "{ broken")
        for change in (lambda: config_store.set_app_option("Entry", "format_bar", "true"),
                       lambda: config_store.write_nickname_colors({}),
                       lambda: save("a", "[IRC]\n"), config_store.initialise):
            with self.assertRaises(config_store.SettingsError):
                change()
        with self.assertLogs(level="ERROR"):
            self.assertEqual(config_store.read_app_settings().sections(), [])
            self.assertEqual(config_store.server_names(), [])
            self.assertEqual(config_store.read_file("a").sections(), ["IRC"])
        self.assertIn("settings.json", config_store.problem())
        with open(self.path("settings.json")) as handle:
            self.assertEqual(handle.read(), "{ broken")


class Converting(Base):
    def test_a_file_for_a_server_that_has_settings_is_reported_once_and_moved_aside(self):
        save("libera", "[IRC]\nnickname = me\n")
        self.write("Libera.rudeserver", "[IRC]\nnickname = other\n")
        problems = config_store.initialise()
        self.assertEqual(len(problems), 1)
        self.assertIn("moved to old_config", problems[0])
        self.assertTrue(os.path.exists(self.path("old_config", "Libera.rudeserver")))
        self.assertEqual(config_store.read_file("libera").get("IRC", "nickname"), "me")
        self.assertEqual(config_store.initialise(), [])

    def old_files(self):
        shutil.copy(DEFAULTS / "gui_config.ini", self.path("gui_config.ini"))
        self.write("Libera.rudeserver", "[IRC]\nserver_name = Libera\nport = 6697\nsasl_password = s3cret%#\n")
        self.write("nickname_colours.json", '{"anna": "#111111"}')
        self.write("nickname_colours_bak.json", '{"anna": "#222222"}')
        self.write("Libera_friend_list.txt", "anna\n")

    def test_everything_is_taken_over_and_the_old_files_are_moved_aside(self):
        self.old_files()
        self.assertEqual(config_store.initialise(), [])
        data = self.raw()
        self.assertEqual(data["servers"], {"Libera": {"server_name": "Libera", "port": 6697, "sasl_password": "s3cret%#"}})
        self.assertEqual(data["app"]["Chat"]["chat_font_size"], 12)
        self.assertEqual(data["app"]["Utility"]["minimize_to_tray"], False)
        self.assertEqual((data["nickname_colours"], data["nickname_colours_backup"]),
                         ({"anna": "#111111"}, {"anna": "#222222"}))
        self.assertEqual(sorted(os.listdir(self.path("old_config"))),
                         ["Libera.rudeserver", "gui_config.ini", "nickname_colours.json", "nickname_colours_bak.json"])
        self.assertEqual(sorted(os.listdir(self.folder)), ["Libera_friend_list.txt", "old_config", "settings.json"])

    def test_a_repaired_app_file_is_read_later_without_undoing_changes(self):
        self.write("gui_config.ini", "not an ini file\n")
        self.assertEqual(len(config_store.initialise()), 1)
        config_store.set_app_option("Chat", "chat_font_size", "20")
        self.assertEqual(config_store.initialise(), [])  # Still broken: no second warning
        self.assertIn("gui_config.ini", os.listdir(self.folder))

        self.write("gui_config.ini", "[Chat]\nchat_font_size = 15\n[Utility]\nminimize_to_tray = False\n")
        self.assertEqual(config_store.initialise(), [])
        app = self.raw()["app"]
        self.assertEqual((app["Chat"]["chat_font_size"], app["Utility"]["minimize_to_tray"]), (20, False))
        self.assertNotIn("app_file_pending", self.raw())
        self.assertTrue(os.path.exists(self.path("old_config", "gui_config.ini")))

    def test_a_second_start_changes_nothing(self):
        self.old_files()
        config_store.initialise()
        before = self.raw()
        self.assertEqual(config_store.initialise(), [])
        self.assertEqual(self.raw(), before)

    def test_a_new_folder_gets_the_defaults_and_libera(self):
        self.assertEqual(config_store.initialise(), [])
        self.assertEqual(config_store.server_names(), ["libera"])
        self.assertEqual(config_store.read_app_settings().get("Chat", "window_bg"), "#1b1e20")

    def test_a_server_file_that_cannot_be_read_is_left_and_no_default_server_replaces_it(self):
        self.write("mine.rudeserver", "not an ini file")
        with self.assertLogs(level="ERROR"):
            problems = config_store.initialise()
        self.assertIn("mine.rudeserver", problems[0])
        self.assertEqual(config_store.server_names(), [])
        self.assertTrue(os.path.exists(self.path("mine.rudeserver")))
        self.write("mine.rudeserver", "[IRC]\nnickname = fixed\n")  # Put right, it is taken in at the next start
        self.assertEqual(config_store.initialise(), [])
        self.assertEqual(config_store.server_names(), ["mine"])

    def test_a_server_file_never_replaces_saved_settings(self):
        save("Libera", "[IRC]\nnickname = kept\n")
        self.write("libera.rudeserver", "[IRC]\nnickname = other\n")
        self.assertEqual(len(config_store.initialise()), 1)
        self.assertEqual(config_store.read_file("Libera").get("IRC", "nickname"), "kept")

    def test_files_an_older_version_saved_in_the_system_encoding_convert(self):
        self.write("a.rudeserver", "[IRC]\nnickname = José\n", encoding="cp1252")
        with mock.patch("locale.getencoding", return_value="cp1252"):
            config_store.initialise()
        self.assertEqual(config_store.read_file("a").get("IRC", "nickname"), "José")

    def test_nothing_is_moved_when_the_new_file_cannot_be_written(self):
        self.old_files()
        with mock.patch.object(config_store, "write_text_atomically_sync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                config_store.initialise()
        self.assertIn("gui_config.ini", os.listdir(self.folder))
        self.assertNotIn("old_config", os.listdir(self.folder))


class NothingElseReadsSettings(unittest.TestCase):
    def test_settings_are_opened_only_by_the_store(self):
        allowed = {"Util/config_store.py", "Util/server_defaults.py"}
        opens = re.compile(r"ConfigParser\(|layered_server_config\(|join\([^)\n]*(settings\.json|gui_config\.ini|rudeserver)")
        found = [f"{path.relative_to(SOURCE).as_posix()}: {line.strip()}"
                 for path in SOURCE.rglob("*.py") if path.relative_to(SOURCE).as_posix() not in allowed
                 for line in path.read_text(encoding="utf-8").splitlines()
                 if opens.search(line) and "RawConfigParser" not in line]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
