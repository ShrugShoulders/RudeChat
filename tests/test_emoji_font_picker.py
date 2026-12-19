"""The emoji font drop-down: Automatic, the installed emoji fonts, and a saved font that is not installed."""
import os
import unittest
from unittest import mock

from settings_helper import save, temporary_settings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QWidget
    from rudechat4.Components.rude_emoji_font_picker import AUTOMATIC, OTHER, RudeEmojiFontPicker
    from rudechat4.Util import config_store, fonts
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


@unittest.skipIf(IMPORT_ERROR, f"GUI dependencies are missing: {IMPORT_ERROR}")
class EmojiFontPicker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.parent = QWidget()

    def picker(self, current="", installed=("Noto Color Emoji", "Twemoji Mozilla", "Hack", "Symbola [XY]")):
        with mock.patch.object(fonts, "installed_families", lambda: list(installed)):
            return RudeEmojiFontPicker(self.parent, current)

    def items(self, picker):
        return [picker.itemText(i) for i in range(picker.count())]

    def test_the_list_holds_automatic_the_emoji_fonts_and_other(self):
        picker = self.picker()
        self.assertEqual(self.items(picker), [AUTOMATIC, "Noto Color Emoji", "Symbola", "Twemoji Mozilla", OTHER])

    def test_blank_is_automatic(self):
        self.assertEqual(self.picker("").family(), "")

    def test_a_saved_installed_font_is_selected_whatever_its_case(self):
        self.assertEqual(self.picker("twemoji mozilla").family(), "Twemoji Mozilla")

    def test_a_saved_font_that_is_not_listed_is_kept(self):
        picker = self.picker("Fancy Emoji")
        self.assertEqual(picker.family(), "Fancy Emoji")
        self.assertEqual(self.items(picker)[-1], OTHER)

    def test_the_labels_are_never_returned_as_a_font(self):
        picker = self.picker()
        picker.setCurrentIndex(picker.count() - 1)
        self.assertEqual(picker.family(), "")

    def test_the_option_is_known_to_the_settings_window(self):
        from rudechat4.GUI.rude_config_gui import RudeConfigGui
        self.assertEqual(RudeConfigGui.NEW_GUI_OPTIONS["Chat"]["emoji_font_family"], "")


    def test_the_settings_window_shows_and_saves_the_choice(self):
        from rudechat4.GUI.rude_config_gui import RudeConfigGui
        temporary_settings(self)
        save(config_store.APP, "[Chat]\nwindow_bg = #000000\nemoji_font_family = Fancy Emoji\n")
        saved = []
        editor = RudeConfigGui(self.parent, config_store.APP, lambda: saved.append(True))
        picker = editor.entries[("Chat", "emoji_font_family")]
        self.assertIsInstance(picker, RudeEmojiFontPicker)
        self.assertEqual(picker.family(), "Fancy Emoji")
        picker.setCurrentIndex(0)   # Automatic
        editor.save_config()
        self.assertEqual(saved, [True])
        self.assertEqual(config_store.read_app_settings().get("Chat", "emoji_font_family", fallback="x"), "")


if __name__ == "__main__":
    unittest.main()
