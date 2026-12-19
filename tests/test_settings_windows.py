"""The tabbed settings window: unsaved changes, what a save writes, and what happens when a tab is left."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import QApplication, QDialog, QFontDialog, QMessageBox
    from rudechat4.rude_gui import RudeGui
    from rudechat4.GUI import settings_window
    from rudechat4.GUI.gui_shutdown import ShutdownMixin
    from rudechat4.Util import config_store
    from rudechat4.Util.fonts import load_bundled_fonts
except ImportError:  # GUI dependencies are missing
    RudeGui = None

DEFAULTS = Path(__file__).resolve().parent.parent / "src" / "rudechat4" / "DefaultConfig"

from settings_helper import temporary_settings


@unittest.skipIf(RudeGui is None, "GUI dependencies are missing")
class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        load_bundled_fonts()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        temporary_settings(self, self.folder)
        shutil.copytree(DEFAULTS, self.folder, dirs_exist_ok=True)
        shutil.copyfile(os.path.join(self.folder, "libera.rudeserver"), os.path.join(self.folder, "other.rudeserver"))
        config_store.initialise()
        timer = mock.patch.object(QTimer, "singleShot", lambda _ms, function: function())
        timer.start()
        self.addCleanup(timer.stop)
        warning = mock.patch.object(QMessageBox, "warning")
        self.warning = warning.start()
        self.addCleanup(warning.stop)

        self.applied = []
        self.gui = SimpleNamespace(
            apply_app_settings=lambda: self.applied.append("app"),
            apply_server_settings=lambda: self.applied.append("servers"),
            flush_nickname_colors=lambda: None,
            reset_nick_colors=lambda: self.applied.append("colours"))
        self.window = settings_window.SettingsWindow(self.gui)
        self.answer = "cancel"
        self.asked = []
        self.window.ask = lambda title: self.asked.append(title) or self.answer
        self.window.show()
        self.addCleanup(self.close)

    def close(self):
        self.answer = "discard"
        self.window.close()

    def form(self, tab):
        return self.window.pages[tab].form

    def edit(self, tab, section, option, text):
        entry = self.form(tab).entries[(section, option)]
        entry.setText(text)

    def app_value(self, section, option):
        return config_store.read_app_settings().get(section, option)

    def title(self, tab):
        return self.window.tabs.tabText(list(self.window.pages).index(tab))


class Tabs(Base):
    def test_a_new_window_has_nothing_to_save(self):
        for name, page in self.window.pages.items():
            with self.subTest(tab=name):
                self.assertFalse(page.is_dirty())
                self.assertFalse(page.save_button.isEnabled())
                self.assertFalse(page.revert_button.isEnabled())

    def test_every_app_setting_is_on_exactly_one_tab(self):
        settings = config_store.read_app_settings()
        expected = {(section, option) for section in settings.sections() for option in settings.options(section)}
        shown = [key for tab in settings_window.APP_TABS for key in self.form(tab).entries]
        self.assertEqual(len(shown), len(set(shown)))
        self.assertLessEqual(expected, set(shown))

    def test_a_reloaded_tab_still_has_the_options_the_file_lacks(self):
        for tab in settings_window.APP_TABS:
            with self.subTest(tab=tab):
                before = set(self.form(tab).entries)
                self.window.pages[tab].revert()
                self.assertEqual(set(self.form(tab).entries), before)
                self.assertTrue(before)

    def test_an_edit_marks_the_tab_and_undoing_it_clears_the_mark(self):
        self.edit("appearance", "Chat", "chat_bg", "#000000")
        page = self.window.pages["appearance"]
        self.assertTrue(page.save_button.isEnabled())
        self.assertIn("•", self.title("appearance"))
        self.edit("appearance", "Chat", "chat_bg", "#1b1e20")
        self.assertFalse(page.save_button.isEnabled())
        self.assertNotIn("•", self.title("appearance"))

    def test_revert_drops_the_change(self):
        self.edit("appearance", "Chat", "chat_bg", "#000000")
        self.window.pages["appearance"].revert_button.click()
        self.assertFalse(self.window.pages["appearance"].is_dirty())
        self.assertEqual(self.app_value("Chat", "chat_bg"), "#1b1e20")

    def test_save_writes_what_changed_and_keeps_changes_made_elsewhere(self):
        self.edit("chat", "Utility", "tab_complete_terminator", ",")
        config_store.set_app_option("Entry", "format_bar", "true")  # The shortcut, while the window is open
        self.assertTrue(self.window.pages["chat"].save())
        self.assertEqual(self.app_value("Utility", "tab_complete_terminator"), ",")
        self.assertEqual(self.app_value("Entry", "format_bar"), "True")
        self.assertEqual(self.applied, ["app"])
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.window.pages["chat"].is_dirty())

    def test_the_font_dialog_sets_the_family_size_and_style_and_they_save(self):
        form = self.form("appearance")
        picker = form.entries[("Chat", "chat_font_family")]
        self.assertEqual(self.app_value("Chat", "chat_font_style"), "")

        def accept(dialog):
            font = QFont("Hack", 20)
            font.setBold(True)
            font.setItalic(True)
            font.setUnderline(True)
            dialog.setCurrentFont(font)
            dialog.accept()
            return QDialog.DialogCode.Accepted

        with mock.patch.object(QFontDialog, "exec", accept):
            picker.choose()
        self.assertEqual(form.entries[("Chat", "chat_font_size")].text(), "20")
        self.assertEqual(form.entries[("Chat", "chat_font_style")].text(), "bold italic underline")
        self.assertTrue(self.window.pages["appearance"].is_dirty())
        self.assertTrue(self.window.pages["appearance"].save())
        self.assertEqual(self.app_value("Chat", "chat_font_style"), "bold italic underline")
        self.assertEqual(self.app_value("Chat", "chat_font_size"), "20")
        self.assertEqual(self.app_value("Chat", "window_font_style"), "")   # The other fonts keep theirs

    def test_the_style_fields_are_on_the_appearance_tab(self):
        entries = self.form("appearance").entries
        for section, name in (("Chat", "window"), ("Chat", "chat"), ("Entry", "entry"), ("Lists", "list")):
            self.assertIn((section, f"{name}_font_style"), entries)
            self.assertNotIn((section, f"{name}_font_style"), self.form("chat").entries)

    def test_saving_one_tab_leaves_another_tabs_changes_unsaved(self):
        self.edit("appearance", "Chat", "chat_bg", "#000000")
        self.edit("chat", "Utility", "tab_complete_terminator", ",")
        self.window.pages["chat"].save()
        self.assertEqual(self.app_value("Chat", "chat_bg"), "#1b1e20")
        self.assertTrue(self.window.pages["appearance"].is_dirty())


class Leaving(Base):
    def setUp(self):
        super().setUp()
        self.window.show_tab("appearance")
        self.edit("appearance", "Chat", "chat_bg", "#000000")

    def current(self):
        return list(self.window.pages)[self.window.tabs.currentIndex()]

    def test_cancel_stays_on_the_tab_with_the_change(self):
        self.window.show_tab("dcc")
        self.assertEqual(self.asked, ["Appearance"])
        self.assertEqual(self.current(), "appearance")
        self.assertTrue(self.window.pages["appearance"].is_dirty())

    def test_save_saves_and_moves_on(self):
        self.answer = "save"
        self.window.show_tab("dcc")
        self.assertEqual(self.current(), "dcc")
        self.assertEqual(self.app_value("Chat", "chat_bg"), "#000000")

    def test_discard_drops_the_change_and_moves_on(self):
        self.answer = "discard"
        self.window.show_tab("dcc")
        self.assertEqual(self.current(), "dcc")
        self.assertEqual(self.app_value("Chat", "chat_bg"), "#1b1e20")
        self.assertFalse(self.window.pages["appearance"].is_dirty())

    def test_a_save_that_is_refused_stays_on_the_tab(self):
        self.edit("appearance", "Chat", "chat_bg", "no such colour")
        self.answer = "save"
        self.window.show_tab("dcc")
        self.assertEqual(self.current(), "appearance")
        self.assertTrue(self.warning.called)
        self.assertEqual(self.app_value("Chat", "chat_bg"), "#1b1e20")

    def test_closing_the_window_asks(self):
        self.assertFalse(self.window.close())
        self.assertTrue(self.window.isVisible())
        self.answer = "discard"
        self.assertTrue(self.window.close())

    def test_quitting_is_called_off_by_cancel(self):
        gui = SimpleNamespace(settings_window=self.window, shutting_down=True, minimize_to_tray=False,
                              minimize_before_quit=True, log_on=False)
        ShutdownMixin.run_shutdown(gui, None)  # Would fail on the missing attributes if it carried on
        self.assertFalse(gui.shutting_down)
        self.assertTrue(gui.minimize_to_tray)

    def test_saving_while_quitting_does_not_apply(self):
        self.answer = "save"
        self.assertTrue(self.window.settle())
        self.assertEqual(self.app_value("Chat", "chat_bg"), "#000000")
        self.assertEqual(self.applied, [])
        self.assertFalse(self.window.isVisible())


class Servers(Base):
    def setUp(self):
        super().setUp()
        self.page = self.window.pages["servers"]

    def nickname(self, name):
        return config_store.read_file(name).get("IRC", "nickname")

    def test_switching_servers_with_changes_asks(self):
        self.edit("servers", "IRC", "nickname", "Ruder")
        self.page.selector.setCurrentText("other")
        self.assertEqual(self.page.selector.currentText(), "libera")
        self.answer = "save"
        self.page.selector.setCurrentText("other")
        self.assertEqual(self.page.selector.currentText(), "other")
        self.assertEqual(self.nickname("libera"), "Ruder")
        self.assertEqual(self.nickname("other"), "Rude")
        self.assertFalse(self.page.is_dirty())

    def test_a_new_server_can_be_saved_twice(self):
        self.page.form.rename_choice = lambda old, new: "copy"
        self.edit("servers", "IRC", "server_name", "Third")
        self.assertTrue(self.page.save())
        self.assertEqual(self.page.selector.currentText(), "third")
        self.edit("servers", "IRC", "nickname", "Ruder")
        self.assertTrue(self.page.save())
        self.assertEqual(self.nickname("third"), "Ruder")
        self.assertEqual(self.applied, ["servers", "servers"])
        self.warning.assert_not_called()

    def test_changing_only_the_capitals_of_a_name_updates_that_server(self):
        self.edit("servers", "IRC", "server_name", "LIBERA")
        self.assertTrue(self.page.save())
        self.assertEqual(config_store.server_names(), ["libera", "other"])
        self.assertEqual(config_store.read_file("libera").get("IRC", "server_name"), "LIBERA")
        self.warning.assert_not_called()

    def test_a_channel_list_change_counts_as_unsaved(self):
        self.form("servers").set_channels("#a,#b", "auto_join_channels")
        self.assertTrue(self.page.is_dirty())
        self.assertTrue(self.page.save_button.isEnabled())


class RenamingAndDeleting(Base):
    def setUp(self):
        super().setUp()
        self.page = self.window.pages["servers"]
        self.window.show_tab("servers")
        self.moved = []
        self.busy = False
        self.gui.server_busy = lambda name: self.busy
        self.gui.replace_server = lambda old, new=None, files=None, apply=True: self.moved.append((old, new, files))
        self.other_name("Other")  # The fixture's two servers otherwise share a server_name

    def other_name(self, name):
        other = config_store.read_file("other")
        other.set("IRC", "server_name", name)
        config_store.write_file("other", other)

    def rename(self, name, choice):
        self.page.form.rename_choice = lambda old, new: choice
        self.edit("servers", "IRC", "server_name", name)
        return self.page.save()

    def test_rename_replaces_the_server_and_keeps_its_settings(self):
        before = config_store.read_file("libera").get("IRC", "server")
        self.assertTrue(self.rename("Freenode", "rename"))
        self.assertEqual(config_store.server_names(), ["freenode", "other"])
        saved = config_store.read_file("freenode")
        self.assertEqual((saved.get("IRC", "server_name"), saved.get("IRC", "server")), ("Freenode", before))
        self.assertEqual(self.moved, [("libera", "freenode", ("Libera", "Freenode"))])
        self.assertEqual(self.page.selector.currentText(), "freenode")
        self.assertFalse(self.page.is_dirty())

    def test_files_another_server_still_uses_stay(self):
        self.other_name("Libera")
        self.assertTrue(self.rename("Freenode", "rename"))
        self.assertEqual(self.moved, [("libera", "freenode", None)])

    def test_another_servers_server_name_is_taken_too(self):
        self.other_name("Zed")
        for choice in ("rename", "copy"):
            self.assertFalse(self.rename("zed", choice))
            self.assertIn("saved as 'other'", self.warning.call_args[0][2])
        self.page.revert()
        self.page.add_button.click()
        for option, value in (("server_name", "ZED"), ("server", "irc.example.net"), ("nickname", "me")):
            self.page.form.entries[("IRC", option)].setText(value)
        self.assertFalse(self.page.save())
        self.assertEqual(config_store.server_names(), ["libera", "other"])

    def test_a_server_can_be_renamed_back_to_its_entry_name_but_not_copied_onto_it(self):
        self.assertTrue(self.rename("Freenode", "rename"))
        current = config_store.read_file("freenode")
        current.set("IRC", "server_name", "Elsewhere")
        config_store.write_file("freenode", current)
        self.page.revert()
        self.assertFalse(self.rename("Freenode", "copy"))
        self.assertTrue(self.rename("Freenode", "rename"))
        self.assertEqual(config_store.server_names(), ["freenode", "other"])

    def test_add_a_copy_keeps_the_original(self):
        self.assertTrue(self.rename("Third", "copy"))
        self.assertEqual(config_store.server_names(), ["libera", "other", "third"])
        self.assertEqual(self.moved, [])

    def test_cancel_saves_nothing(self):
        self.assertFalse(self.rename("Third", "cancel"))
        self.assertEqual(config_store.server_names(), ["libera", "other"])
        self.assertTrue(self.page.is_dirty())

    def test_a_connecting_server_is_not_renamed_or_deleted(self):
        self.busy = True
        self.assertFalse(self.rename("Third", "rename"))
        self.page.revert()
        self.page.delete_button.click()
        self.assertEqual(config_store.server_names(), ["libera", "other"])
        self.assertEqual(self.moved, [])

    def test_delete_asks_first(self):
        with mock.patch.object(settings_window.QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.page.delete_button.click()
        self.assertEqual(config_store.server_names(), ["libera", "other"])
        with mock.patch.object(settings_window.QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.page.delete_button.click()
            self.assertEqual(config_store.server_names(), ["other"])
            self.assertEqual(self.page.selector.currentText(), "other")
            self.page.delete_button.click()
        self.assertEqual(config_store.server_names(), [])
        self.assertTrue(self.page.adding)
        self.assertFalse(self.page.delete_button.isEnabled())
        self.assertEqual(self.moved, [("libera", None, None), ("other", None, None)])


class AddingAServer(Base):
    def setUp(self):
        super().setUp()
        self.page = self.window.pages["servers"]
        self.window.show_tab("servers")
        self.page.add_button.click()

    def field(self, option):
        return self.page.form.entries[("IRC", option)]

    def fill(self, **values):
        for option, value in values.items():
            self.field(option).setText(value)

    def test_the_form_starts_without_a_name_address_or_nickname(self):
        self.assertEqual([self.field(o).text() for o in ("server_name", "server", "nickname", "port")], ["", "", "", "6697"])
        self.assertTrue(self.page.banner.isVisible())
        self.assertEqual((self.page.save_button.text(), self.page.revert_button.text()), ("Save Server", "Cancel"))
        self.assertTrue(self.page.save_button.isEnabled())
        self.assertFalse(self.page.add_button.isEnabled())

    def test_required_fields_are_marked_until_they_are_filled(self):
        self.assertTrue(self.page.form.labels[("IRC", "server")].text().endswith("*"))
        self.assertIn("border", self.field("server").styleSheet())
        self.fill(server="irc.oftc.net")
        self.assertEqual(self.field("server").styleSheet(), "")

    def test_saving_with_fields_missing_says_which_and_saves_nothing(self):
        for values in ({}, {"server_name": "oftc"}, {"server_name": "oftc", "server": "irc.oftc.net", "nickname": "  "}):
            self.fill(**values)
            self.page.save_button.click()
            self.assertIn("Nickname", self.warning.call_args[0][2])
            self.assertEqual(config_store.server_names(), ["libera", "other"])
            self.assertTrue(self.page.adding)
        self.assertEqual(self.applied, [])

    def test_a_filled_in_server_is_saved_and_connected(self):
        self.fill(server_name="OFTC", server="irc.oftc.net", nickname="me")
        self.page.save_button.click()
        self.assertEqual(config_store.server_names(), ["libera", "oftc", "other"])
        saved = config_store.read_file("oftc")
        self.assertEqual((saved.get("IRC", "server"), saved.get("IRC", "nickname")), ("irc.oftc.net", "me"))
        self.assertEqual(saved.get("IRC", "server_password"), "")
        self.assertEqual(self.applied, ["servers"])
        self.assertEqual(self.page.selector.currentText(), "oftc")
        self.assertFalse(self.page.adding or self.page.banner.isVisible() or self.page.is_dirty())

    def test_pasted_spaces_are_not_saved(self):
        self.fill(server_name="OFTC", server=" irc.oftc.net ", nickname="me ")
        self.page.save_button.click()
        with open(config_store.settings_path(), encoding="utf-8") as handle:
            saved = json.load(handle)["servers"]["oftc"]
        self.assertEqual((saved["server"], saved["nickname"]), ("irc.oftc.net", "me"))

    def test_cancel_goes_back_to_the_server_that_was_shown(self):
        self.fill(server_name="oftc")
        self.page.revert_button.click()
        self.assertEqual(self.page.selector.currentText(), "libera")
        self.assertEqual(self.page.selector.count(), 2)
        self.assertEqual(self.field("server_name").text(), "Libera")

    def test_leaving_a_half_filled_server_asks(self):
        self.fill(server_name="oftc")
        self.page.selector.setCurrentText("other")
        self.assertTrue(self.page.adding)
        self.answer = "discard"
        self.page.selector.setCurrentText("other")
        self.assertEqual(self.page.selector.currentText(), "other")
        self.assertEqual(self.page.selector.count(), 2)

    def test_a_blank_form_survives_a_look_at_another_tab(self):
        self.window.show_tab("dcc")
        self.window.show_tab("servers")
        self.assertTrue(self.page.adding)
        self.assertEqual(self.asked, [])

    def test_a_name_in_use_is_refused(self):
        self.fill(server_name="Other", server="irc.example.net", nickname="me")
        self.page.save_button.click()
        self.assertIn("already a server", self.warning.call_args[0][2])
        self.assertTrue(self.page.adding)


class Colours(Base):
    def setUp(self):
        super().setUp()
        config_store.write_nickname_colors({"anna": "#111111", "ben": "#222222"})
        self.window.show_tab("colours")
        self.page = self.window.pages["colours"]

    def test_changes_wait_for_save_and_keep_nicknames_added_meanwhile(self):
        editor = self.page.editor
        editor.save_changes("anna", "#333333")
        editor.selectedKey = "ben"
        editor.delete_option()
        self.assertEqual(config_store.read_nickname_colors(), {"anna": "#111111", "ben": "#222222"})
        self.assertTrue(self.page.save_button.isEnabled())
        config_store.write_nickname_colors({"anna": "#111111", "ben": "#222222", "cat": "#444444"})
        self.assertTrue(self.page.save())
        self.assertEqual(config_store.read_nickname_colors(), {"anna": "#333333", "cat": "#444444"})
        self.assertEqual(self.applied, ["colours"])

    def test_discard_restores_the_list(self):
        self.page.editor.save_changes("anna", "#333333")
        self.answer = "discard"
        self.window.show_tab("dcc")
        self.assertEqual(self.page.editor.color_options["anna"], "#111111")


@unittest.skipIf(RudeGui is None, "GUI dependencies are missing")
class Menus(unittest.TestCase):
    def test_the_three_menu_items_open_their_tabs(self):
        for method, tab in ((RudeGui.open_gui_config_window, "appearance"),
                            (RudeGui.open_client_config_window, "servers"),
                            (RudeGui.open_color_selector, "colours")):
            opened = []
            method(SimpleNamespace(open_settings=opened.append))
            self.assertEqual(opened, [tab])


if __name__ == "__main__":
    unittest.main()
