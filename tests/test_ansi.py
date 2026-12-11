import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Util.rude_formatter import RudeFormatter
except ImportError:  # GUI dependencies are missing
    RudeFormatter = None


@unittest.skipIf(RudeFormatter is None, "GUI dependencies are missing")
class AnsiSequences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style = SimpleNamespace(chat_font_family="Courier", chat_font_size=12, window_bg="#000000",
                                window_fg="#ffffff", url_color="#0000ff")
        cls.formatter = RudeFormatter(style)

    def text(self, line):
        return "".join(run for run, _ in self.formatter.decoder(line))

    def runs(self, line):
        return self.formatter.decoder(line)

    def test_true_colour_with_exactly_enough_values(self):
        runs = self.runs("\x1b[38;2;10;20;30mred\x1b[0m")
        self.assertEqual(self.text("\x1b[38;2;10;20;30mred\x1b[0m"), "red")
        self.assertEqual(runs[0][1].foreground().color().getRgb()[:3], (10, 20, 30))

    def test_true_colour_missing_a_value_does_not_raise(self):
        self.assertEqual(self.text("\x1b[38;2;10;20mtext"), "text")

    def test_superscript_digit_does_not_raise(self):
        # int("²") raises, so the old code dropped the line. The text must still show.
        self.assertIn("text", self.text("a\x1b[²mtext"))

    def test_erase_sequence_keeps_the_text_after_it(self):
        self.assertEqual(self.text("ab\x1b[2Kcd\x1b[1mef"), "abcdef")

    def test_cursor_and_private_sequences_are_dropped(self):
        self.assertEqual(self.text("a\x1b[2;5Hb\x1b[?25lc"), "abc")

    def test_bare_sequence_resets(self):
        runs = self.runs("\x1b[1mbold\x1b[mplain")
        self.assertTrue(runs[0][1].font().bold())
        self.assertFalse(runs[1][1].font().bold())

    def test_trailing_semicolon_counts_a_zero(self):
        runs = self.runs("\x1b[1mbold\x1b[1;mplain")
        self.assertEqual("".join(r for r, _ in runs), "boldplain")
        self.assertFalse(runs[-1][1].font().bold())

    def test_cut_off_sequence_is_shown_as_text(self):
        self.assertEqual(self.text("a\x1b[31"), "a31")

    def test_ordinary_colours_still_work(self):
        self.assertEqual(self.text("\x1b[31mred\x1b[0m done"), "red done")


@unittest.skipIf(RudeFormatter is None, "GUI dependencies are missing")
class IrcColourCodes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style = SimpleNamespace(chat_font_family="Courier", chat_font_size=12, window_bg="#000000",
                                window_fg="#ffffff", url_color="#0000ff")
        cls.formatter = RudeFormatter(style)

    def runs(self, line):
        return self.formatter.decoder(line)

    @staticmethod
    def look(fmt):
        return (fmt.foreground().color().name(), fmt.background().style(), fmt.background().color().name())

    def default(self):
        return self.look(self.runs("plain")[0][1])

    def test_a_bare_code_returns_to_the_default_colours(self):
        runs = self.runs("\x0304red\x03 plain")
        self.assertNotEqual(self.look(runs[0][1]), self.default())
        self.assertEqual(self.look(runs[1][1]), self.default())

    def test_a_bare_code_also_clears_the_background(self):
        runs = self.runs("\x0304,02both\x03 after")
        self.assertEqual(self.look(runs[1][1]), self.default())

    def test_a_foreground_only_code_keeps_the_background(self):
        runs = self.runs("\x0304,02a\x0305b")
        self.assertEqual(runs[0][1].background().color().name(), runs[1][1].background().color().name())
        self.assertNotEqual(runs[1][1].background().style(), self.default()[1])

    def test_a_comma_without_digits_is_text(self):
        self.assertEqual("".join(t for t, _ in self.runs("\x0304, hello")), ", hello")
        self.assertEqual("".join(t for t, _ in self.runs("\x03,5 hello")), ",5 hello")

    def test_ninety_nine_is_the_default_colour(self):
        runs = self.runs("\x0304red\x0399 plain")
        self.assertEqual(self.look(runs[1][1]), self.default())

    def test_the_menu_wrapper_ends_with_the_default_colour(self):
        runs = self.runs("\x0304red\x03 after")
        self.assertEqual("".join(t for t, _ in runs), "red after")
        self.assertEqual(self.look(runs[-1][1]), self.default())


@unittest.skipIf(RudeFormatter is None, "GUI dependencies are missing")
class ColourArt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style = SimpleNamespace(chat_font_family="Courier", chat_font_size=12, window_bg="#000000",
                                window_fg="#ffffff", url_color="#0000ff")
        cls.formatter = RudeFormatter(style)

    def test_background_spaces_become_non_breaking(self):
        runs = self.formatter.decoder("a \x0304,04   \x03 b")
        self.assertEqual([text for text, _ in runs], ["a ", "\u00a0\u00a0\u00a0", " b"])

    def test_spaces_with_no_background_stay_spaces(self):
        runs = self.formatter.decoder("\x0304   x")
        self.assertEqual("".join(text for text, _ in runs), "   x")

    def test_art_wider_than_the_view_still_paints(self):
        from PyQt6.QtGui import QTextCursor
        from PyQt6.QtWidgets import QTextEdit
        box = QTextEdit()
        box.resize(300, 120)
        cursor = box.textCursor()
        for text, fmt in self.formatter.decoder("<+bot> \x0304,04" + " " * 80):
            cursor.insertText(text, fmt)
        box.show()
        self.app.processEvents()
        image = box.grab().toImage()
        red = sum(1 for x in range(0, image.width(), 2) for y in range(0, image.height(), 2)
                  if image.pixelColor(x, y).name() == "#aa0000")
        self.assertGreater(red, 20)


if __name__ == "__main__":
    unittest.main()
