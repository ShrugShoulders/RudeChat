import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QWidget

from rudechat4.Client.rude_ircutil import CommandWords
from rudechat4.Components.rude_message_entry import RudeMessageEntry
from rudechat4.Util import format_codes

app = QApplication.instance() or QApplication([])


class SplitShortcutTests(unittest.TestCase):
    """Split view puts several entry boxes in one window."""

    def setUp(self):
        self.window = QWidget()
        layout = QHBoxLayout(self.window)
        self.entries = [RudeMessageEntry(self.window, spell_enabled=False) for _ in range(3)]
        for entry in self.entries:
            layout.addWidget(entry)
        self.window.show()
        self.window.activateWindow()
        QTest.qWaitForWindowActive(self.window)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()

    def test_formatting_key_reaches_only_the_focused_box(self):
        for focused in self.entries:
            for entry in self.entries:
                entry.clear()
            focused.setFocus()
            QTest.keyClick(focused, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual([entry.text() for entry in self.entries],
                             [format_codes.ITALIC if entry is focused else "" for entry in self.entries])


class CommandTextTests(unittest.TestCase):
    def test_formatting_codes_at_the_ends_of_a_command_message_are_kept(self):
        for code in (format_codes.BOLD, format_codes.ITALIC, format_codes.UNDERLINE, format_codes.INVERSE):
            message = f"{code}waves{code}"
            self.assertEqual(CommandWords(f"/me  {message} ").text_from(1), message)


if __name__ == "__main__":
    unittest.main()
