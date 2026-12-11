import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtGui import QTextCursor
    from PyQt6.QtWidgets import QApplication, QListWidget
    from rudechat4.Components.rude_message_entry import RudeMessageEntry
    from rudechat4.Components.rude_input_filters import TabEventFilter
except ImportError:  # GUI dependencies are missing
    RudeMessageEntry = None

EMOJI = "\U0001F600"  # One Python character, two Qt positions.


@unittest.skipIf(RudeMessageEntry is None, "GUI dependencies are missing")
class EmojiOffsets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def entry(self, text):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        entry.setText(text)
        return entry

    @staticmethod
    def select(entry, start, end):
        """Select the Python range start:end the way a mouse drag would, in Qt positions."""
        text = entry.text()
        cursor = entry.textCursor()
        cursor.setPosition(RudeMessageEntry.to_qt_index(text, start))
        cursor.setPosition(RudeMessageEntry.to_qt_index(text, end), QTextCursor.MoveMode.KeepAnchor)
        entry.setTextCursor(cursor)

    def test_conversion_round_trip(self):
        text = f"a{EMOJI}b{EMOJI}c"
        for index in range(len(text) + 1):
            qt = RudeMessageEntry.to_qt_index(text, index)
            self.assertEqual(RudeMessageEntry.to_python_index(text, qt), index)
        self.assertEqual(RudeMessageEntry.to_qt_index(text, 3), 4)

    def test_cursor_position_is_a_python_index(self):
        entry = self.entry(f"{EMOJI} hello")
        entry.setCursorPosition(3)
        self.assertEqual(entry.cursorPosition(), 3)
        self.assertEqual(entry.text()[:entry.cursorPosition()], f"{EMOJI} h")

    def test_a_format_code_lands_around_the_selection(self):
        entry = self.entry(f"{EMOJI} hello world")
        self.select(entry, 2, 7)
        entry.apply_irc_format("\x02")
        self.assertEqual(entry.text(), f"{EMOJI} \x02hello\x0F world")

    def test_a_colour_code_lands_around_the_selection(self):
        entry = self.entry(f"{EMOJI}{EMOJI} hello world")
        self.select(entry, 3, 8)
        entry.apply_irc_color("04")
        self.assertEqual(entry.text(), f"{EMOJI}{EMOJI} \x0304hello\x03 world")
        self.assertEqual(entry.cursorPosition(), len(f"{EMOJI}{EMOJI} \x0304hello\x03"))

    def test_a_spelling_fix_replaces_the_right_word(self):
        entry = self.entry(f"{EMOJI} helo there")
        entry._replace_range(2, 6, "hello")
        self.assertEqual(entry.text(), f"{EMOJI} hello there")

    def test_the_underline_covers_the_misspelled_word(self):
        entry = RudeMessageEntry(spell_enabled=True)
        self.addCleanup(entry.deleteLater)
        entry.setText(f"{EMOJI} helo there")
        entry.spell.find_misspelled = lambda text: [(2, 6, "helo")]
        entry.run_spell_check()
        self.assertEqual(entry.extraSelections()[0].cursor.selectedText(), "helo")

    def test_tab_completion_with_the_cursor_mid_line(self):
        entry = self.entry(f"{EMOJI} al and more")
        cursor = entry.textCursor()
        cursor.setPosition(5)  # Where the caret sits after "al" in Qt's count. Python's index there is 4.
        entry.setTextCursor(cursor)
        users = QListWidget()
        users.addItem("alice")
        filt = TabEventFilter(entry, users, lambda: SimpleNamespace(mode_values=[]), lambda: ":")
        filt.handle_tab_complete()
        self.assertEqual(entry.text(), f"{EMOJI} alice  and more")


if __name__ == "__main__":
    unittest.main()
