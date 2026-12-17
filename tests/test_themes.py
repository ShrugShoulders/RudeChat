"""Built-in themes: the settings drop-down, readable nickname colours and repainting what is already on screen."""
import configparser
import json
import os
import sys
import types
import unittest
from unittest import mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtGui import QColor, QTextCursor
    from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox, QTextEdit, QWidget
    from rudechat4.GUI.settings_window import AppearancePage
    from rudechat4.Util import config_store, themes
    from rudechat4.Util.rude_formatter import RudeFormatter, recolour_text
    from settings_helper import save, temporary_settings
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e


def colours(name):
    theme = {option: colour for (_section, option), colour in themes.THEMES[name].items()}
    return {key: theme[key] for key in ("chat_bg", "window_bg", "window_fg", "url_color", "main_nickname_color")}


def nick(colour, name):
    c = QColor(colour)
    return f"\x1b[38;2;{c.red()};{c.green()};{c.blue()}m{name}\x1b[0m"


def contrast(first, second):
    a, b = sorted((themes._luminance(QColor(first)), themes._luminance(QColor(second))))
    return (b + 0.05) / (a + 0.05)


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Themes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_default_theme_is_what_the_program_ships_with(self):
        config = configparser.ConfigParser()
        config.read(Path(config_store.__file__).parents[1] / "DefaultConfig" / "gui_config.ini")
        for (section, option), colour in themes.THEMES["RudeChat Dark"].items():
            self.assertEqual(QColor(config.get(section, option)), QColor(colour), option)

    def test_every_theme_sets_the_same_colours_and_its_text_can_be_read(self):
        keys = set(themes.THEMES["RudeChat Dark"])
        for name, theme in themes.THEMES.items():
            with self.subTest(theme=name):
                self.assertEqual(set(theme), keys)
                self.assertTrue(all(QColor(value).isValid() for value in theme.values()))
                self.assertGreater(contrast(theme[("Chat", "chat_fg")], theme[("Chat", "chat_bg")]), 4.5)

    def test_a_bright_colour_is_darkened_on_a_light_background_only(self):
        self.assertEqual(themes.readable_colour("#ffff66", "#1b1e20").name(), "#ffff66")
        for colour in ("#ffff66", "#C0FFEE", "#ffffff"):
            self.assertGreaterEqual(contrast(themes.readable_colour(colour, "#fafafa"), "#fafafa"), 3.4)

    def draw(self, style, text):
        view = QTextEdit()
        cursor = view.textCursor()
        for part, fmt in RudeFormatter(style).decode_message(text):
            cursor.insertText(part, fmt)
        return view

    def shown(self, view, word):
        cursor = view.document().find(word)
        return cursor.charFormat().foreground().color().name()

    def test_text_on_screen_is_repainted_and_can_be_changed_back(self):
        dark, light = colours("RudeChat Dark"), colours("Light")
        style = types.SimpleNamespace(chat_font_family="Hack", chat_font_size=12, **dark)
        text = (f"{nick('#ffee55', 'alice')} {nick(dark['main_nickname_color'], 'me')} "
                f"{nick(dark['window_fg'], 'plain')} \x0304red\x0f https://example.com/")
        view = self.draw(style, text)
        recolour_text(view, dark, light)
        self.assertEqual(self.shown(view, "alice"), themes.readable_colour("#ffee55", light["chat_bg"]).name())
        self.assertEqual(self.shown(view, "me"), QColor(light["main_nickname_color"]).name())
        self.assertEqual(self.shown(view, "plain"), QColor(light["window_fg"]).name())
        self.assertEqual(self.shown(view, "red"), "#aa0000")
        self.assertEqual(self.shown(view, "example.com"), QColor(light["url_color"]).name())
        recolour_text(view, light, dark)
        self.assertEqual(self.shown(view, "alice"), "#ffee55")
        self.assertEqual(self.shown(view, "me"), QColor(dark["main_nickname_color"]).name())
        self.assertEqual(self.shown(view, "example.com"), QColor(dark["url_color"]).name())

    def test_choosing_a_theme_fills_the_fields_and_revert_undoes_it(self):
        temporary_settings(self)
        save(config_store.APP, (Path(config_store.__file__).parents[1] / "DefaultConfig" / "gui_config.ini").read_text())
        window = QWidget()
        window.mark = lambda page, dirty: None
        page = AppearancePage(window)
        self.assertEqual(page.themes.box.currentText(), "RudeChat Dark")
        page.themes.use("Light")
        self.assertEqual(page.themes.box.currentText(), "Light")
        self.assertTrue(page.is_dirty())
        page.form.entries[("Chat", "chat_bg")].setText("#123456")
        self.assertEqual(page.themes.box.currentText(), themes.CUSTOM)
        page.revert()
        self.assertEqual(page.themes.box.currentText(), "RudeChat Dark")
        self.assertFalse(page.is_dirty())

    def page(self):
        temporary_settings(self)
        save(config_store.APP, (Path(config_store.__file__).parents[1] / "DefaultConfig" / "gui_config.ini").read_text())
        window = QWidget()
        window.mark = lambda page, dirty: None
        return AppearancePage(window)

    def test_saving_and_deleting_your_own_theme(self):
        page = self.page()
        page.form.entries[("Chat", "chat_bg")].setText("navy")
        with mock.patch.object(QInputDialog, "getText", return_value=("Mine", True)):
            page.themes.save()
        self.assertEqual(page.themes.box.currentText(), "Mine")
        self.assertTrue(page.themes.delete_button.isEnabled())
        self.assertEqual(themes.THEME_STORE.own()["Mine"][("Chat", "chat_bg")], "#000080")
        page.revert()
        self.assertEqual(page.themes.box.currentText(), "RudeChat Dark")
        self.assertFalse(page.themes.delete_button.isEnabled())
        page.themes.use("Mine")
        self.assertEqual(page.form.entries[("Chat", "chat_bg")].text(), "#000080")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.themes.delete()
        self.assertEqual(themes.THEME_STORE.own(), {})
        self.assertEqual(page.themes.box.currentText(), themes.CUSTOM)

    def test_your_theme_keeps_its_name_beside_a_built_in_one_with_the_same_colours(self):
        page = self.page()
        themes.THEME_STORE.save("Copy", themes.THEMES["Solarized Dark"])
        page.themes.list()
        page.themes.use("Copy")
        self.assertEqual(page.themes.box.currentText(), "Copy")
        self.assertTrue(page.themes.delete_button.isEnabled())

    def test_replacing_a_theme_asks_first_and_built_in_names_are_refused(self):
        page = self.page()
        themes.THEME_STORE.save("Mine", themes.THEMES["Light"])
        with mock.patch.object(QInputDialog, "getText", return_value=("mine", True)), \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            page.themes.save()
        self.assertEqual(themes.THEME_STORE.own()["Mine"], themes.THEME_STORE.own()["Mine"] | {("Chat", "chat_bg"): "#fafafa"})
        with mock.patch.object(QInputDialog, "getText", return_value=("light", True)), \
                mock.patch.object(QMessageBox, "warning") as warning:
            page.themes.save()
        warning.assert_called_once()
        self.assertEqual(list(themes.THEME_STORE.own()), ["Mine"])

    def test_a_shared_file_is_read_and_bad_ones_are_skipped(self):
        temporary_settings(self)
        folder = Path(themes.THEME_STORE.folder())
        folder.mkdir()
        files = {"good": {"name": "Friend", "colours": {"chat_bg": "#112233"}},
                 "injection": {"name": "Evil", "colours": {"chat_bg": "red; border: 1px"}},
                 "path": {"name": "../x", "colours": {"chat_bg": "#000000"}},
                 "empty": {"name": "Nothing", "colours": {}},
                 "list": [1, 2]}
        for stem, data in files.items():
            (folder / f"{stem}.json").write_text(json.dumps(data))
        (folder / "broken.json").write_text("{")
        (folder / "deep.json").write_text("[" * 15000)
        with self.assertLogs(level="WARNING"):
            found = themes.THEME_STORE.own()
        self.assertEqual(list(found), ["Friend"])
        self.assertEqual(found["Friend"][("Chat", "chat_bg")], "#112233")
        self.assertEqual(found["Friend"][("Chat", "chat_fg")], themes.THEMES["RudeChat Dark"][("Chat", "chat_fg")])

    def test_a_new_theme_never_overwrites_another_file(self):
        temporary_settings(self)
        folder = Path(themes.THEME_STORE.folder())
        folder.mkdir()
        (folder / "Mine.json").write_text("not a theme")
        themes.THEME_STORE.save("Mine", themes.THEMES["Light"])
        self.assertEqual((folder / "Mine.json").read_text(), "not a theme")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(list(themes.THEME_STORE.own()), ["Mine"])


if __name__ == "__main__":
    unittest.main()
