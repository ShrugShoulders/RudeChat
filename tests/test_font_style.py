"""The font dialog sets every font value: family, size and the style (bold, italic, underline, strikeout)."""
import configparser
import logging
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtGui import QFont, QTextCharFormat, QTextCursor
    from PyQt6.QtWidgets import QApplication, QDialog, QFontDialog, QLineEdit, QTextEdit
    from rudechat4.Components.rude_font_picker import RudeFontPicker
    from rudechat4.GUI import gui_theme, window_theme
    from rudechat4.GUI.gui_settings import GuiSettingsMixin
    from rudechat4.GUI.rude_config_gui import RudeConfigGui
    from rudechat4.GUI.theme_preview import ThemePreview
    from rudechat4.Util import config_store
    from rudechat4.Util.config_values import FONT_STYLES, checked_font_style, parse_font_style
    from rudechat4.Util.fonts import apply_style, css_style, mono_font, style_of
    from rudechat4.Util.rude_formatter import RudeFormatter, restyle_font
    IMPORT_ERROR = None
except ImportError as e:  # GUI dependencies are missing
    IMPORT_ERROR = e

ALL = "bold italic underline strikeout"


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Words(unittest.TestCase):
    def test_words_are_read_in_any_case_and_order(self):
        self.assertEqual(parse_font_style("Italic, BOLD"), (("bold", "italic"), []))
        self.assertEqual(parse_font_style("strikeout underline"), (("underline", "strikeout"), []))

    def test_other_spellings_are_accepted(self):
        self.assertEqual(parse_font_style("strikethrough oblique")[0], ("italic", "strikeout"))

    def test_nothing_and_normal_mean_no_style(self):
        for text in ("", None, "  ", "normal", "regular", "none"):
            self.assertEqual(parse_font_style(text), ((), []))

    def test_an_unknown_word_is_dropped_with_one_warning_naming_the_key(self):
        with self.assertLogs(level=logging.WARNING) as logged:
            self.assertEqual(checked_font_style("bold glowing", "chat_font_style"), "bold")
        self.assertEqual(len(logged.records), 1)
        self.assertIn("chat_font_style", logged.output[0])
        self.assertIn("glowing", logged.output[0])

    def test_a_good_value_is_written_the_same_way_each_time(self):
        self.assertEqual(checked_font_style("underline, bold"), "bold underline")
        self.assertEqual(checked_font_style(""), "")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Drawing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_css_has_only_what_is_set(self):
        self.assertEqual(css_style(""), "")
        self.assertEqual(css_style("bold"), "font-weight: bold; ")
        self.assertEqual(css_style(ALL),
                         "font-weight: bold; font-style: italic; text-decoration: underline line-through; ")

    def test_no_style_leaves_the_old_style_sheets_unchanged(self):
        self.assertEqual(gui_theme.text_style("#fff", "#000", "Hack", 12),
                         gui_theme.text_style("#fff", "#000", "Hack", 12, ""))
        self.assertNotIn("font-weight", gui_theme.text_style("#fff", "#000", "Hack", 12))
        self.assertTrue(gui_theme.text_style("#fff", "#000", "Hack", 12).endswith("px;"))

    def test_style_sheets_carry_the_style(self):
        self.assertIn("font-weight: bold;", gui_theme.text_style("#fff", "#000", "Hack", 12, "bold"))
        self.assertIn("font-style: italic;", gui_theme.entry_style("#fff", "#000", "#123", "Hack", 12, "italic"))
        gui = types.SimpleNamespace(window_bg="#000", window_font_family="Hack", window_font_size=12,
                                    window_font_style="underline")
        self.assertIn("text-decoration: underline;", gui_theme.users_label_style(gui, "#fff"))

    def test_the_separate_windows_get_the_window_style(self):
        gui = types.SimpleNamespace(window_font_style="bold italic")
        sheet = window_theme.window_stylesheet(gui)
        self.assertIn("font-weight: bold;", sheet)
        self.assertIn("font-style: italic;", sheet)
        self.assertNotIn("font-weight", window_theme.window_stylesheet(types.SimpleNamespace()))

    def test_a_qfont_and_a_text_format_get_every_style(self):
        font = QFont("Hack", 12)
        apply_style(font, ALL)
        self.assertEqual(style_of(font), ALL)
        fmt = QTextCharFormat()
        apply_style(fmt, ALL)
        self.assertTrue(fmt.fontItalic() and fmt.fontUnderline() and fmt.fontStrikeOut())
        self.assertGreaterEqual(fmt.fontWeight(), QFont.Weight.Bold.value)

    def test_mono_font_takes_the_style(self):
        self.assertEqual(style_of(mono_font("Hack", 12, "italic strikeout")), "italic strikeout")
        self.assertEqual(style_of(mono_font("Hack", 12)), "")

    def test_the_chat_text_follows_the_style_and_messages_add_to_it(self):
        style = types.SimpleNamespace(chat_font_family="Hack", chat_font_size=12, chat_font_style="italic",
                                      window_bg="#000000", window_fg="#ffffff", url_color="#0000ff")
        formatter = RudeFormatter(style)

        def runs():
            return {text: fmt for text, fmt in formatter.decode_message("plain \x02bold\x02 end")}

        found = runs()
        plain, bold = found["plain "], found["bold"]
        self.assertTrue(plain.fontItalic())
        self.assertLess(plain.fontWeight(), QFont.Weight.Bold.value)
        self.assertTrue(bold.fontItalic())
        self.assertGreaterEqual(bold.fontWeight(), QFont.Weight.Bold.value)
        style.chat_font_style = "underline"   # A changed setting builds new formats
        again = runs()["plain "]
        self.assertTrue(again.fontUnderline())
        self.assertFalse(again.fontItalic())

    def test_a_style_reaches_the_text_already_shown(self):
        edit = QTextEdit()
        edit.setPlainText("hello there")
        restyle_font(edit, "Hack", 12, "italic underline")
        cursor = QTextCursor(edit.document())
        cursor.setPosition(2)
        fmt = cursor.charFormat()
        self.assertTrue(fmt.fontItalic() and fmt.fontUnderline())
        self.assertFalse(fmt.fontStrikeOut())


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Preview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_preview_shows_the_style(self):
        preview = ThemePreview()
        preview.show_values({("Chat", "chat_font_style"): "bold"})
        self.assertIn("font-weight: bold;", preview.chat.styleSheet())

    def test_half_a_word_is_ignored_quietly(self):
        preview = ThemePreview()
        preview.show_values({("Chat", "chat_font_style"): "bold"})
        with self.assertNoLogs(level=logging.WARNING):
            preview.show_values({("Chat", "chat_font_style"): "bold ita"})
        self.assertIn("font-weight: bold;", preview.chat.styleSheet())
        self.assertNotIn("font-style", preview.chat.styleSheet())


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Dialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_dialog_starts_on_the_saved_style(self):
        picker = RudeFontPicker(None, "Hack", lambda: "14", lambda: ALL)
        font = picker.dialog().currentFont()
        self.assertEqual((font.pointSize(), style_of(font)), (14, ALL))

    def test_no_style_field_means_a_plain_start(self):
        self.assertEqual(style_of(RudeFontPicker(None, "Hack").dialog().currentFont()), "")

    def test_accepting_sends_the_size_and_the_style(self):
        picker = RudeFontPicker(None, "Hack", lambda: "14", lambda: "bold")
        seen = []
        picker.sizeChosen.connect(lambda size: seen.append(("size", size)))
        picker.styleChosen.connect(lambda style: seen.append(("style", style)))

        def accept(dialog):
            font = QFont("Hack", 18)
            apply_style(font, "italic strikeout")
            dialog.setCurrentFont(font)
            dialog.accept()
            return QDialog.DialogCode.Accepted

        with mock.patch.object(QFontDialog, "exec", accept):
            picker.choose()
        self.assertEqual(seen, [("size", 18), ("style", "italic strikeout")])

    def test_cancelling_changes_nothing(self):
        picker = RudeFontPicker(None, "Hack", lambda: "14", lambda: "bold")
        seen = []
        picker.sizeChosen.connect(seen.append)
        picker.styleChosen.connect(seen.append)
        with mock.patch.object(QFontDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected):
            picker.choose()
        self.assertEqual(seen, [])

    def test_a_style_taken_off_in_the_dialog_is_sent_as_empty(self):
        picker = RudeFontPicker(None, "Hack", lambda: "14", lambda: ALL)
        seen = []
        picker.styleChosen.connect(seen.append)

        def accept(dialog):
            dialog.setCurrentFont(QFont("Hack", 14))
            dialog.accept()
            return QDialog.DialogCode.Accepted

        with mock.patch.object(QFontDialog, "exec", accept):
            picker.choose()
        self.assertEqual(seen, [""])


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Settings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def read(self, text):
        parser = configparser.ConfigParser()
        parser.read_string(text)
        gui = type("Reader", (GuiSettingsMixin,), {})()
        with mock.patch.object(config_store, "read_app_settings", return_value=parser):
            gui.read_config()
        return gui

    def test_each_font_has_its_own_style(self):
        gui = self.read("[Chat]\nchat_font_style = bold italic\nwindow_font_style = underline\n"
                        "[Entry]\nentry_font_style = strikeout\n[Lists]\nlist_font_style = Italic, Bold\n")
        self.assertEqual((gui.chat_font_style, gui.window_font_style, gui.entry_font_style, gui.list_font_style),
                         ("bold italic", "underline", "strikeout", "bold italic"))

    def test_a_file_without_them_means_no_style(self):
        gui = self.read("[Chat]\nchat_font_size = 12\n")
        for name in ("window", "chat", "entry", "list"):
            self.assertEqual(getattr(gui, f"{name}_font_style"), "")

    def test_a_bad_word_is_dropped_and_the_rest_kept(self):
        with self.assertLogs(level=logging.WARNING):
            gui = self.read("[Chat]\nchat_font_style = bold sparkly\n")
        self.assertEqual(gui.chat_font_style, "bold")

    def test_the_default_file_and_the_added_options_list_all_four(self):
        defaults = configparser.ConfigParser()
        defaults.read(os.path.join(os.path.dirname(config_store.__file__), "..", "DefaultConfig", "gui_config.ini"))
        for section, option in (("Chat", "window_font_style"), ("Chat", "chat_font_style"),
                                ("Entry", "entry_font_style"), ("Lists", "list_font_style")):
            self.assertTrue(defaults.has_option(section, option), option)
            self.assertIn(option, RudeConfigGui.NEW_GUI_OPTIONS[section])


if __name__ == "__main__":
    unittest.main()
