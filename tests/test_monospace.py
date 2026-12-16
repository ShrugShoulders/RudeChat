"""A monospace font is used on every system: the bundled Hack is loaded, a chosen font is checked, and every
style sheet and text format ends in a monospace face."""
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtGui import QFont, QFontDatabase
    from PyQt6.QtWidgets import QApplication, QTextEdit
    from rudechat4.Util import fonts
    from rudechat4.Util.rude_formatter import RudeFormatter, restyle_font, set_monospace_family
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e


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
        self.assertIsNone(fonts.monospace_problem("Hack"))

    def test_loading_twice_is_harmless(self):
        fonts.load_bundled_fonts()
        self.assertTrue(fonts.is_fixed("Hack"))

    def test_a_missing_folder_loads_nothing_and_does_not_raise(self):
        self.assertEqual(fonts.load_bundled_fonts("/no/such/folder"), [])

    def test_a_good_font_is_kept_and_spelled_as_qt_spells_it(self):
        self.assertEqual(fonts.usable_family("hack"), "Hack")
        self.assertEqual(fonts.usable_family("  Hack "), "Hack")

    def test_a_missing_font_becomes_hack(self):
        self.assertIn("not installed", fonts.monospace_problem("No Such Font Anywhere"))
        self.assertEqual(fonts.usable_family("No Such Font Anywhere"), "Hack")

    def test_an_empty_name_becomes_hack(self):
        self.assertEqual(fonts.usable_family(""), "Hack")
        self.assertIsNotNone(fonts.monospace_problem(""))

    def test_a_proportional_font_becomes_hack(self):
        proportional = next((f for f in QFontDatabase.families() if not QFontDatabase.isFixedPitch(f)), None)
        if proportional is None:
            self.skipTest("this system has no proportional font")
        self.assertIn("not a monospace", fonts.monospace_problem(proportional))
        self.assertEqual(fonts.usable_family(proportional), "Hack")

    def test_a_font_reported_as_proportional_is_refused(self):
        with mock.patch.object(fonts, "is_fixed", lambda family: family == "Hack"), \
                mock.patch.object(fonts, "installed_families", lambda: ["Hack", "Fancy Sans"]):
            self.assertIn("not a monospace", fonts.monospace_problem("fancy sans"))
            self.assertEqual(fonts.usable_family("fancy sans"), "Hack")

    def test_without_hack_the_system_fixed_font_is_used(self):
        system = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
        with mock.patch.object(fonts, "installed_families", lambda: ["Something"]), \
                mock.patch.object(fonts, "is_fixed", lambda family: False):
            self.assertEqual(fonts.usable_family("Gone"), system or "monospace")

    def test_family_list_ends_in_the_fallbacks_without_repeats(self):
        self.assertEqual(fonts.family_list("Menlo"), ["Menlo", "Hack", "monospace"])
        self.assertEqual(fonts.family_list("Hack"), ["Hack", "monospace"])
        self.assertEqual(fonts.family_list("hack"), ["hack", "monospace"])

    def test_the_style_sheet_family_is_a_list_that_ends_in_monospace(self):
        self.assertEqual(fonts.css_family("Menlo"), '"Menlo", "Hack", monospace')
        self.assertEqual(fonts.css_family("Hack"), '"Hack", monospace')

    def test_a_font_name_cannot_add_style_rules(self):
        value = fonts.css_family('Courier"; background: red; } QWidget { color: blue')
        for bad in (";", "}", "{", ":"):
            self.assertNotIn(bad, value.replace('", "', ""))
        self.assertTrue(value.endswith('"Hack", monospace'))

    def test_mono_font_is_fixed_pitch_with_the_monospace_hint(self):
        font = fonts.mono_font("No Such Font Anywhere", 14)
        self.assertTrue(font.fixedPitch())
        self.assertEqual(font.styleHint(), QFont.StyleHint.Monospace)
        self.assertEqual(font.families()[-2:], ["Hack", "monospace"])
        self.assertEqual(font.pointSize(), 14)

    def test_text_formats_carry_the_fallbacks(self):
        edit = QTextEdit()
        edit.setPlainText("x")
        restyle_font(edit, "Menlo", 13)
        fmt = edit.document().begin().begin().fragment().charFormat()
        self.assertEqual(fmt.fontFamilies()[-2:], ["Hack", "monospace"])
        self.assertTrue(fmt.fontFixedPitch())

    def test_decoded_chat_runs_carry_the_fallbacks(self):
        style = types.SimpleNamespace(chat_font_family="Menlo", chat_font_size=12, window_bg="#000000",
                                      window_fg="#ffffff", url_color="#0000ff")
        runs = RudeFormatter(style).decode_message("hello \x02bold\x02\n")
        self.assertTrue(runs)
        for text, fmt in runs:
            self.assertEqual(fmt.fontFamilies()[-2:], ["Hack", "monospace"])
            self.assertTrue(fmt.fontFixedPitch())

    def test_the_shipped_defaults_name_the_bundled_font(self):
        path = os.path.join(os.path.dirname(fonts.FONT_DIR), "..", "DefaultConfig", "gui_config.ini")
        with open(path, encoding="utf-8") as handle:
            lines = [line.strip() for line in handle if "_font_family" in line]
        self.assertEqual(len(lines), 4)
        for line in lines:
            self.assertTrue(line.endswith("= Hack"), line)

    def test_set_monospace_family_keeps_the_plain_family_too(self):
        from PyQt6.QtGui import QTextCharFormat
        fmt = QTextCharFormat()
        set_monospace_family(fmt, "Menlo")
        self.assertEqual(fmt.fontFamily(), "Menlo")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class InTheWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fonts.load_bundled_fonts()

    def test_read_config_replaces_a_bad_font_with_hack(self):
        import tempfile
        from rudechat4 import rude_gui
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "gui_config.ini"), "w", encoding="utf-8") as handle:
                handle.write("[Chat]\nchat_font_family = No Such Font Anywhere\nwindow_font_family = hack\n"
                             "[Lists]\nlist_font_family =\n")
            gui = types.SimpleNamespace()
            with mock.patch.object(rude_gui, "G_CONFIG_DIR", folder):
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
        for key in ("window", "chat", "entry", "list"):
            setattr(gui, f"{key}_font_family", "Menlo")
            setattr(gui, f"{key}_font_size", 12)
        for key in ("window_fg", "window_bg", "chat_fg", "chat_bg", "entry_fg", "entry_bg", "entry_selected_bg",
                    "list_bg", "list_user_fg", "list_channel_fg", "scrollbar_bg"):
            setattr(gui, key, "#123456")
        rude_gui.RudeGui.set_gui_theme(gui)
        self.assertTrue(gui.chat_box.font.fixedPitch())
        for name in ("chat_box", "topic_label", "text_field", "user_selector_list", "channel_selector_list",
                     "user_selector_label", "channel_selector_label", "id_label"):
            with self.subTest(widget=name):
                self.assertIn('font-family: "Menlo", "Hack", monospace;', getattr(gui, name).sheets[-1])

    def test_a_pop_out_names_a_monospace_fallback_too(self):
        from rudechat4.GUI import rude_popout

        class Widget:
            def __init__(self):
                self.sheets = []

            def setStyleSheet(self, text):
                self.sheets.append(text)

        parent = types.SimpleNamespace(chat_fg="#fff", chat_bg="#000", list_user_fg="#fff", list_bg="#000",
                                       scrollbar_bg="#222", chat_font_family="Menlo", chat_font_size=12,
                                       list_font_family="Menlo", list_font_size=12, window_font_family="Menlo",
                                       window_font_size=12)
        ui = types.SimpleNamespace(parentGui=parent, display_text=Widget(), user_list=Widget(), topic_label=Widget(),
                                   user_label=Widget())
        rude_popout.RudePopout.set_theme(ui, Widget())
        for name in ("display_text", "user_list", "topic_label", "user_label"):
            with self.subTest(widget=name):
                self.assertIn('"Menlo", "Hack", monospace', getattr(ui, name).sheets[-1])


if __name__ == "__main__":
    unittest.main()
