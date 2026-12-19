"""Fonts: the bundled Hack is loaded, any installed font the user chooses is used, a missing one is replaced, and every
style sheet and text format ends in a monospace face."""
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from rudechat4.Util import config_store
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QFont, QFontDatabase, QTextCharFormat
    from PyQt6.QtWidgets import QApplication, QStyleOptionViewItem, QTextEdit
    from rudechat4.Util import fonts
    from rudechat4.Util.rude_formatter import RudeFormatter, restyle_font, set_monospace_family
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from settings_helper import save, temporary_settings


def css_monospace():
    """The system monospace font as a style sheet writes it: quoted, unless it is the generic keyword."""
    name = fonts.system_monospace()
    return name if name == "monospace" else f'"{name}"'


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Monospace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.loaded = fonts.load_bundled_fonts()

    def test_the_font_files_and_licence_are_in_the_package(self):
        names = sorted(os.listdir(fonts.FONT_DIR))
        for name in ("Hack-Regular.ttf", "Hack-Bold.ttf", "Hack-Italic.ttf", "Hack-BoldItalic.ttf", "LICENSE-Hack.md"):
            self.assertIn(name, names)

    def test_every_bundled_file_loads_as_the_hack_family(self):
        # This checks the files themselves, not a copy of Hack the machine may already have installed.
        for name in sorted(os.listdir(fonts.FONT_DIR)):
            if name.endswith(".ttf"):
                with self.subTest(name=name):
                    identifier = QFontDatabase.addApplicationFont(os.path.join(fonts.FONT_DIR, name))
                    self.assertGreaterEqual(identifier, 0)
                    self.assertEqual(QFontDatabase.applicationFontFamilies(identifier), ["Hack"])

    def test_hack_loads_and_is_monospace(self):
        self.assertIn("Hack", self.loaded + list(QFontDatabase.families()))
        self.assertTrue(fonts.is_fixed("Hack"))
        self.assertIsNone(fonts.font_problem("Hack"))

    def test_loading_twice_is_harmless(self):
        fonts.load_bundled_fonts()
        self.assertTrue(fonts.is_fixed("Hack"))

    def test_a_missing_folder_loads_nothing_and_does_not_raise(self):
        self.assertEqual(fonts.load_bundled_fonts("/no/such/folder"), [])

    def test_a_good_font_is_kept_and_spelled_as_qt_spells_it(self):
        self.assertEqual(fonts.usable_family("hack"), "Hack")
        self.assertEqual(fonts.usable_family("  Hack "), "Hack")

    def test_a_font_from_two_makers_is_found_by_its_plain_name(self):
        # How Windows and Linux list Hack when the user's copy and the bundled one differ in maker.
        listed = ["Hack [SRC]", "Hack [simple]", "Menlo"]
        with mock.patch.object(fonts, "installed_families", lambda: listed), \
                mock.patch.object(fonts, "is_fixed", lambda family: True):
            for typed in ("Hack", "hack", "Hack [SRC]"):
                self.assertIsNone(fonts.font_problem(typed), typed)
                self.assertEqual(fonts.usable_family(typed), "Hack")

    def test_one_monospace_copy_of_a_font_is_enough(self):
        with mock.patch.object(fonts, "installed_families", lambda: ["Twin [a]", "Twin [b]"]), \
                mock.patch.object(fonts.QFontDatabase, "isFixedPitch", lambda name: name == "Twin [b]"):
            self.assertIsNone(fonts.font_problem("Twin"))

    def test_the_picker_shows_the_font_in_use(self):
        from rudechat4.Components.rude_font_picker import RudeFontPicker
        self.assertEqual(RudeFontPicker(None, "Gone Font").currentText(), "Hack")  # What is drawn instead

    def test_a_new_family_is_reported_once(self):
        from rudechat4.Components.rude_font_picker import RudeFontPicker
        picker, heard = RudeFontPicker(None, "Hack"), []
        picker.familyChanged.connect(heard.append)
        for family in ("A & B", "A & B"):
            picker.setCurrentText(family)
        self.assertEqual((picker.currentText(), picker.text(), heard), ("A & B", "A && B", ["A & B"]))

    def test_the_dialog_changes_the_family_only_when_accepted(self):
        from rudechat4.Components import rude_font_picker as module
        picker = module.RudeFontPicker(None, "Hack")
        for accepted, wanted in ((False, "Hack"), (True, "Menlo")):
            chosen = module.QDialog.DialogCode.Accepted if accepted else module.QDialog.DialogCode.Rejected
            with mock.patch.object(module.QFontDialog, "exec", lambda dialog: chosen), \
                    mock.patch.object(module.QFontDialog, "selectedFont", lambda dialog: QFont("Menlo [maker]", 30)):
                picker.choose()
            self.assertEqual(picker.currentText(), wanted)

    def test_accepting_the_dialog_also_gives_its_size(self):
        from rudechat4.Components import rude_font_picker as module
        field, heard = ["14"], []
        picker = module.RudeFontPicker(None, "Hack", lambda: field[0])
        picker.sizeChosen.connect(heard.append)
        self.assertEqual(picker.dialog().currentFont().pointSize(), 14)  # The dialog starts at the size in use
        field[0] = ""
        self.assertEqual(picker.dialog().currentFont().pointSize(), 12)
        for size in (18, 2, 500):
            with mock.patch.object(module.QFontDialog, "exec", lambda dialog: module.QDialog.DialogCode.Accepted), \
                    mock.patch.object(module.QFontDialog, "selectedFont", lambda dialog, size=size: QFont("Menlo", size)):
                picker.choose()
        self.assertEqual(heard, [18, 4, 96])
        heard.clear()
        with mock.patch.object(module.QFontDialog, "exec", lambda dialog: module.QDialog.DialogCode.Rejected):
            picker.choose()
        self.assertEqual(heard, [])

    def test_the_dialog_sample_is_drawn_in_the_chosen_font(self):
        from rudechat4.Components.rude_font_picker import QLineEdit, RudeFontPicker
        dialog = RudeFontPicker(None, "Hack").dialog()
        self.assertIn('"Hack"', dialog.findChild(QLineEdit).styleSheet())

    def test_a_missing_font_becomes_hack(self):
        self.assertIn("not installed", fonts.font_problem("No Such Font Anywhere"))
        self.assertEqual(fonts.usable_family("No Such Font Anywhere"), "Hack")

    def test_an_empty_name_becomes_hack(self):
        self.assertEqual(fonts.usable_family(""), "Hack")
        self.assertIsNotNone(fonts.font_problem(""))

    def test_a_proportional_font_is_used_as_chosen(self):
        with mock.patch.object(fonts, "is_fixed", lambda family: family == "Hack"), \
                mock.patch.object(fonts, "installed_families", lambda: ["Hack", "Fancy Sans"]):
            self.assertIsNone(fonts.font_problem("fancy sans"))
            self.assertEqual(fonts.usable_family("fancy sans"), "Fancy Sans")
            font = fonts.mono_font("Fancy Sans", 12)
            fmt = QTextCharFormat()
            set_monospace_family(fmt, "Fancy Sans")
        fonts._proportional.clear()
        self.assertEqual(font.families()[0], "Fancy Sans")
        self.assertFalse(font.fixedPitch())
        self.assertFalse(fmt.fontFixedPitch())

    def test_without_hack_the_system_fixed_font_is_used(self):
        with mock.patch.object(fonts, "installed_families", lambda: ["Something"]), \
                mock.patch.object(fonts, "is_fixed", lambda family: False):
            expected = fonts.system_monospace(refresh=True)   # Nothing usable is installed: the generic name
            self.assertEqual(expected, "monospace")
            self.assertEqual(fonts.usable_family("Gone"), expected)
        fonts.system_monospace(refresh=True)

    def test_family_list_ends_in_the_fallbacks_without_repeats(self):
        emoji = [fonts.emoji_family()] if fonts.emoji_family() else []
        mono = fonts.system_monospace()
        self.assertEqual(fonts.family_list("Fancy Mono"), ["Fancy Mono", "Hack", mono] + emoji)
        self.assertEqual(fonts.family_list("Hack"), ["Hack", mono] + emoji)
        self.assertEqual(fonts.family_list("hack"), ["hack", mono] + emoji)
        self.assertEqual(fonts.family_list(mono)[:2], [mono, "Hack"])   # Not listed twice

    def test_the_generic_monospace_name_is_not_in_the_lists_when_a_real_font_exists(self):
        # Asking Qt for the family "monospace" makes it scan every font alias, which logged a warning and cost
        # about 100 ms at start-up.
        if fonts.system_monospace() == "monospace":
            self.skipTest("this system has none of the usual monospace fonts")
        self.assertNotIn("monospace", fonts.family_list("Fancy Mono"))
        self.assertNotIn("monospace", fonts.css_family("Fancy Mono"))
        self.assertNotIn("monospace", fonts.mono_font("Fancy Mono", 12).families())

    def test_the_system_monospace_font_is_real_and_fixed_width(self):
        name = fonts.system_monospace()
        if name != "monospace":
            self.assertIn(name, QFontDatabase.families())
            self.assertTrue(fonts.is_fixed(name))

    def test_the_first_usual_monospace_font_that_is_installed_wins(self):
        with mock.patch.object(fonts, "installed_families", lambda: ["Courier New", "Consolas", "Hack"]), \
                mock.patch.object(fonts, "is_fixed", lambda family: True):
            self.assertEqual(fonts.system_monospace(refresh=True), "Consolas")
        with mock.patch.object(fonts, "installed_families", lambda: ["Hack"]), \
                mock.patch.object(fonts, "is_fixed", lambda family: True):
            self.assertEqual(fonts.system_monospace(refresh=True), "monospace")
        fonts.system_monospace(refresh=True)

    def test_the_emoji_font_is_found_and_comes_last(self):
        found = fonts.emoji_family()
        if found is None:
            self.skipTest("this system has no emoji font")
        self.assertIn(found.casefold(), [name.casefold() for name in fonts.EMOJI_FAMILIES])
        self.assertEqual(fonts.family_list("Fancy Mono")[-1], found)
        self.assertTrue(fonts.css_family("Fancy Mono").endswith(f'"{found}"'))
        self.assertEqual(fonts.mono_font("Fancy Mono", 12).families()[-1], found)

    def test_a_font_installed_on_purpose_beats_noto_color_emoji(self):
        # Noto Color Emoji comes with the system and can be broken, so a font installed on purpose wins.
        with mock.patch.object(fonts, "installed_families", lambda: ["Noto Color Emoji", "Twemoji Mozilla", "Hack"]):
            self.assertEqual(fonts.emoji_family(refresh=True), "Twemoji Mozilla")
        with mock.patch.object(fonts, "installed_families", lambda: ["Noto Emoji", "Hack"]):
            self.assertEqual(fonts.emoji_family(refresh=True), "Noto Emoji")
        fonts.emoji_family(refresh=True)

    def test_a_chosen_emoji_font_wins_when_it_is_installed(self):
        try:
            with mock.patch.object(fonts, "installed_families", lambda: ["Noto Color Emoji", "My Emoji", "Hack"]):
                fonts.set_emoji_choice("my emoji")
                self.assertEqual(fonts.emoji_family(refresh=True), "My Emoji")
                self.assertEqual(fonts.family_list("Hack")[-1], "My Emoji")
                fonts.set_emoji_choice("Not Installed")   # Falls back to the automatic choice
                self.assertEqual(fonts.emoji_family(refresh=True), "Noto Color Emoji")
                fonts.set_emoji_choice("")
                self.assertEqual(fonts.emoji_family(refresh=True), "Noto Color Emoji")
        finally:
            fonts.set_emoji_choice("")
            fonts.emoji_family(refresh=True)

    def test_the_first_emoji_font_in_the_list_wins(self):
        with mock.patch.object(fonts, "installed_families", lambda: ["Noto Color Emoji", "segoe ui emoji", "Hack"]):
            self.assertEqual(fonts.emoji_family(refresh=True), "segoe ui emoji")
        with mock.patch.object(fonts, "installed_families", lambda: ["Noto Color Emoji", "Hack"]):
            self.assertEqual(fonts.emoji_family(refresh=True), "Noto Color Emoji")
        fonts.emoji_family(refresh=True)   # Back to this system's own answer

    def test_no_emoji_font_gives_no_entry_and_one_warning(self):
        with mock.patch.object(fonts, "installed_families", lambda: ["Hack"]), \
                self.assertLogs(level="WARNING") as logged:
            self.assertIsNone(fonts.emoji_family(refresh=True))
            self.assertEqual(fonts.family_list("Fancy Mono"), ["Fancy Mono", "Hack", fonts.system_monospace()])
            self.assertIsNone(fonts.emoji_family())   # Remembered: no second look
        self.assertEqual(len(logged.records), 1)
        self.assertIn("Noto Color Emoji", logged.output[0])
        fonts.emoji_family(refresh=True)

    def test_a_name_listed_as_an_emoji_font_is_not_repeated_if_chosen(self):
        found = fonts.emoji_family()
        if found is None:
            self.skipTest("this system has no emoji font")
        self.assertEqual(fonts.family_list(found).count(found), 1)

    def test_the_style_sheet_family_is_a_list_that_ends_in_monospace(self):
        tail = f', "{fonts.emoji_family()}"' if fonts.emoji_family() else ""
        mono = css_monospace()
        self.assertEqual(fonts.css_family("Fancy Mono"), f'"Fancy Mono", "Hack", {mono}' + tail)
        self.assertEqual(fonts.css_family("Hack"), f'"Hack", {mono}' + tail)

    def test_a_font_name_cannot_add_style_rules(self):
        value = fonts.css_family('Courier"; background: red; } QWidget { color: blue')
        for bad in (";", "}", "{", ":"):
            self.assertNotIn(bad, value.replace('", "', ""))
        self.assertIn('"Hack", ' + css_monospace(), value)

    def test_mono_font_is_fixed_pitch_with_the_monospace_hint(self):
        font = fonts.mono_font("No Such Font Anywhere", 14)
        self.assertTrue(font.fixedPitch())
        self.assertEqual(font.styleHint(), QFont.StyleHint.Monospace)
        self.assertEqual(font.families()[:3], ["No Such Font Anywhere", "Hack", fonts.system_monospace()])
        self.assertEqual(font.pointSize(), 14)

    def test_text_formats_carry_the_fallbacks(self):
        edit = QTextEdit()
        edit.setPlainText("x")
        restyle_font(edit, "Fancy Mono", 13)
        fmt = edit.document().begin().begin().fragment().charFormat()
        self.assertEqual(fmt.fontFamilies()[:3], ["Fancy Mono", "Hack", fonts.system_monospace()])
        self.assertTrue(fmt.fontFixedPitch())

    def test_decoded_chat_runs_carry_the_fallbacks(self):
        style = types.SimpleNamespace(chat_font_family="Fancy Mono", chat_font_size=12, window_bg="#000000",
                                      window_fg="#ffffff", url_color="#0000ff")
        runs = RudeFormatter(style).decode_message("hello \x02bold\x02\n")
        self.assertTrue(runs)
        for text, fmt in runs:
            self.assertEqual(fmt.fontFamilies()[:3], ["Fancy Mono", "Hack", fonts.system_monospace()])
            self.assertTrue(fmt.fontFixedPitch())

    def test_the_shipped_defaults_name_the_bundled_font(self):
        path = os.path.join(os.path.dirname(fonts.FONT_DIR), "..", "DefaultConfig", "gui_config.ini")
        with open(path, encoding="utf-8") as handle:
            lines = [line.strip() for line in handle if "_font_family" in line and not line.startswith("emoji_")]
        self.assertEqual(len(lines), 4)
        for line in lines:
            self.assertTrue(line.endswith("= Hack"), line)

    def test_set_monospace_family_keeps_the_plain_family_too(self):
        from PyQt6.QtGui import QTextCharFormat
        fmt = QTextCharFormat()
        set_monospace_family(fmt, "Fancy Mono")
        self.assertEqual(fmt.fontFamily(), "Fancy Mono")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class InTheWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fonts.load_bundled_fonts()

    def test_read_config_replaces_a_bad_font_with_hack(self):
        import tempfile
        from rudechat4 import rude_gui
        from rudechat4.GUI import gui_settings
        with tempfile.TemporaryDirectory() as folder:
            temporary_settings(self, folder)
            save(config_store.APP, "[Chat]\nchat_font_family = No Such Font Anywhere\nwindow_font_family = hack\n"
                                   "[Lists]\nlist_font_family =\n")
            gui = types.SimpleNamespace()
            rude_gui.RudeGui.read_config(gui)
        self.assertEqual(gui.chat_font_family, "Hack")
        self.assertEqual(gui.window_font_family, "Hack")
        self.assertEqual(gui.list_font_family, "Hack")
        self.assertEqual(gui.entry_font_family, "Hack")  # Missing from the file: the default is Hack

    def test_every_style_sheet_names_a_monospace_fallback(self):
        from rudechat4 import rude_gui

        class Widget:
            def __init__(self):
                self.sheets, self.font = [], None

            def setStyleSheet(self, text):
                self.sheets.append(text)

            def styleSheet(self):
                return self.sheets[-1] if self.sheets else ""

            def setFont(self, font):
                self.font = font

            def set_link_color(self, color):
                pass

        names = ("chat_box", "topic_label", "master", "text_field", "user_selector_list", "channel_selector_list",
                 "user_selector_label", "channel_selector_label", "id_label")
        gui = types.SimpleNamespace(**{name: Widget() for name in names})
        gui.setStyleSheet = lambda text: None
        gui.url_color = "#3d85c6"
        gui.list_channel_current_bg = "blue"
        gui.highlight_who_channels = lambda: None
        gui.apply_window_themes = lambda: None
        for key in ("window", "chat", "entry", "list"):
            setattr(gui, f"{key}_font_family", "Fancy Mono")
            setattr(gui, f"{key}_font_size", 12)
            setattr(gui, f"{key}_font_style", "")
        for key in ("window_fg", "window_bg", "chat_fg", "chat_bg", "entry_fg", "entry_bg", "entry_selected_bg",
                    "list_bg", "list_user_fg", "list_channel_fg", "scrollbar_bg"):
            setattr(gui, key, "#123456")
        rude_gui.RudeGui.set_gui_theme(gui)
        self.assertTrue(gui.chat_box.font.fixedPitch())
        for name in ("chat_box", "topic_label", "text_field", "user_selector_list", "channel_selector_list",
                     "user_selector_label", "channel_selector_label", "id_label"):
            with self.subTest(widget=name):
                self.assertIn(f'font-family: "Fancy Mono", "Hack", {css_monospace()}', getattr(gui, name).sheets[-1])

    def test_a_pop_out_names_a_monospace_fallback_too(self):
        from rudechat4.GUI import rude_popout

        class Widget:
            def __init__(self):
                self.sheets = []

            def setStyleSheet(self, text):
                self.sheets.append(text)

        class Entry(Widget):
            def set_preview_colors(self, foreground, background):
                pass

        class Label(Widget):
            def set_link_color(self, color):
                pass

        parent = types.SimpleNamespace(chat_fg="#fff", chat_bg="#000", list_user_fg="#fff", list_bg="#000",
                                       scrollbar_bg="#222", chat_font_family="Fancy Mono", chat_font_size=12,
                                       list_font_family="Fancy Mono", list_font_size=12, window_font_family="Fancy Mono",
                                       window_font_size=12, window_fg="#fff", window_bg="#000", entry_fg="#fff",
                                       entry_bg="#111", entry_selected_bg="#0ff", entry_font_family="Fancy Mono",
                                       entry_font_size=12, url_color="#38c")
        ui = types.SimpleNamespace(parentGui=parent, display_text=Widget(), user_list=Widget(), topic_label=Label(),
                                   user_label=Widget(), input=Entry())
        rude_popout.RudePopout.set_theme(ui, Widget())
        for name in ("display_text", "user_list", "topic_label", "user_label", "input"):
            with self.subTest(widget=name):
                self.assertIn(f'"Fancy Mono", "Hack", {css_monospace()}', getattr(ui, name).sheets[-1])


if __name__ == "__main__":
    unittest.main()
