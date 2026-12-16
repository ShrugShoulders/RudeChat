import configparser
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtGui import QShortcut
    from PyQt6.QtWidgets import QApplication, QWidget
    from rudechat4.Util import shortcuts
    from rudechat4.Components.rude_message_entry import RudeMessageEntry
    from rudechat4.GUI.rude_config_gui import RudeConfigGui
except ImportError:  # GUI dependencies are missing
    shortcuts = None


def parsed(text):
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(text)
    return config


@unittest.skipIf(shortcuts is None, "GUI dependencies are missing")
class ReadShortcuts(unittest.TestCase):
    def test_missing_section_gives_the_defaults(self):
        self.assertEqual(shortcuts.read_shortcuts(parsed("")), {k: shortcuts.normalise(v) for k, v in shortcuts.DEFAULTS.items()})

    def test_a_key_can_be_changed(self):
        values = shortcuts.read_shortcuts(parsed("[Shortcuts]\nformat_bold = Ctrl+Shift+B\n"))
        self.assertEqual(values["format_bold"], "Ctrl+Shift+B")
        self.assertEqual(values["format_italic"], "Ctrl+I")

    def test_blank_turns_an_action_off(self):
        values = shortcuts.read_shortcuts(parsed("[Shortcuts]\nnext_channel_alt =\n"))
        self.assertEqual(values["next_channel_alt"], "")

    def test_unreadable_key_goes_back_to_the_default(self):
        values = shortcuts.read_shortcuts(parsed("[Shortcuts]\nformat_bold = Banana+Q\n"))
        self.assertEqual(values["format_bold"], "Ctrl+B")

    def test_plain_letter_is_refused(self):
        self.assertIn("Ctrl or Alt", shortcuts.problem_with("A"))
        self.assertIn("Ctrl or Alt", shortcuts.problem_with("Shift+A"))

    def test_function_and_page_keys_are_allowed_alone(self):
        for key in ("F5", "PgUp", "PgDown"):
            self.assertIsNone(shortcuts.problem_with(key), key)

    def test_copy_and_paste_are_reserved(self):
        self.assertIn("copy, paste", shortcuts.problem_with("Ctrl+V"))
        values = shortcuts.read_shortcuts(parsed("[Shortcuts]\nformat_bold = Ctrl+C\n"))
        self.assertEqual(values["format_bold"], "Ctrl+B")

    def test_a_key_taken_twice_keeps_the_first(self):
        values = shortcuts.read_shortcuts(parsed("[Shortcuts]\nformat_bold = Ctrl+]\n"))
        self.assertEqual(values["next_channel"], "Ctrl+]")
        self.assertEqual(values["format_bold"], "Ctrl+B")

    def test_conflicts_are_reported_for_the_editor(self):
        values = shortcuts.default_shortcuts()
        values["format_italic"] = values["format_bold"]
        problems = shortcuts.problems_in(values)
        self.assertEqual(len(problems), 1)
        self.assertIn("Italic", problems[0])
        self.assertEqual(shortcuts.problems_in(shortcuts.default_shortcuts()), [])

    def test_blank_keys_never_conflict(self):
        values = {k: "" for k in shortcuts.DEFAULTS}
        self.assertEqual(shortcuts.problems_in(values), [])


@unittest.skipIf(shortcuts is None, "GUI dependencies are missing")
class HelpLines(unittest.TestCase):
    def test_defaults_are_listed(self):
        lines = shortcuts.help_lines()
        self.assertIn("Ctrl+], PgDown - Cycles to the next channel", lines)
        self.assertIn("Ctrl+B - Inserts bold formatting into the selected text", lines)

    def test_changed_keys_show_up(self):
        lines = shortcuts.help_lines({"format_bold": "Ctrl+Shift+B", "next_channel": "Alt+Right"})
        self.assertIn("Ctrl+Shift+B - Inserts bold formatting into the selected text", lines)
        self.assertIn("Alt+Right, PgDown - Cycles to the next channel", lines)
        self.assertFalse(any(line.startswith("Ctrl+B ") for line in lines))

    def test_an_action_that_is_off_is_left_out(self):
        lines = shortcuts.help_lines({"format_bold": "", "next_channel_alt": ""})
        self.assertFalse(any("bold" in line for line in lines))
        self.assertIn("Ctrl+] - Cycles to the next channel", lines)

    def test_everything_off(self):
        lines = shortcuts.help_lines({option: "" for option in shortcuts.DEFAULTS})
        self.assertEqual(lines[0], "No keyboard shortcuts are set.")

    def test_every_action_has_a_help_line(self):
        covered = {option for options, _ in shortcuts._HELP for option in options}
        self.assertEqual(covered, set(shortcuts.DEFAULTS))

    def test_the_client_help_follows_the_gui_settings(self):
        from test_capabilities import make_client, RudeChatClient
        if RudeChatClient is None:
            self.skipTest("GUI dependencies are missing")
        client = make_client()
        client.gui.shortcut_keys = {**shortcuts.default_shortcuts(), "format_bold": "Ctrl+Shift+B"}
        lines = client.help_categories()["Key Bindings"]
        self.assertIn("Ctrl+Shift+B - Inserts bold formatting into the selected text", lines)
        self.assertEqual(lines[-1], "_________")


@unittest.skipIf(shortcuts is None, "GUI dependencies are missing")
class Widgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def keys(entry):
        return sorted(s.key().toString() for s in entry.findChildren(QShortcut) if s.isEnabled())

    def test_entry_uses_the_defaults(self):
        entry = RudeMessageEntry()
        self.assertEqual(len(self.keys(entry)), 7)
        self.assertIn("Ctrl+B", self.keys(entry))
        self.assertIn("Ctrl+K", self.keys(entry))

    def test_entry_shortcuts_can_be_replaced(self):
        entry = RudeMessageEntry(format_shortcuts={**shortcuts.default_shortcuts(), "format_bold": "Ctrl+Shift+B", "format_inverse": ""})
        self.assertIn("Ctrl+Shift+B", self.keys(entry))
        self.assertNotIn("Ctrl+B", self.keys(entry))
        self.assertEqual(len(self.keys(entry)), 6)
        entry.set_format_shortcuts(shortcuts.default_shortcuts())
        self.assertEqual(len(self.keys(entry)), 7)
        self.assertIn("Ctrl+B", self.keys(entry))

    def test_bold_shortcut_wraps_the_selection(self):
        entry = RudeMessageEntry(format_shortcuts={**shortcuts.default_shortcuts(), "format_bold": "Ctrl+Shift+B"})
        entry.setPlainText("hello")
        entry.selectAll()
        bold = [s for s in entry.findChildren(QShortcut) if s.isEnabled() and s.key().toString() == "Ctrl+Shift+B"]
        self.assertEqual(len(bold), 1)
        bold[0].activated.emit()
        self.assertIn("\x02hello", entry.toPlainText())

    def test_editor_saves_a_changed_shortcut_and_refuses_a_clash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "gui_config.ini")
            Path(path).write_text("[Chat]\nwindow_bg = #000000\n")
            saved = []
            parent = QWidget()
            editor = RudeConfigGui(parent, path, lambda: saved.append(True))
            editor.entries[("Shortcuts", "format_bold")].setKeySequence(
                shortcuts.QKeySequence("Ctrl+Shift+B"))
            editor.save_config()
            self.assertEqual(saved, [True])
            self.assertEqual(shortcuts.read_shortcuts(parsed(Path(path).read_text()))["format_bold"], "Ctrl+Shift+B")

            # A clash is refused and nothing is written. The warning box is replaced so the test doesn't block.
            from rudechat4.GUI import rude_config_gui
            shown = []
            original = rude_config_gui.QMessageBox.warning
            rude_config_gui.QMessageBox.warning = lambda *a, **k: shown.append(a[2])
            try:
                before = Path(path).read_text()
                editor.entries[("Shortcuts", "format_italic")].setKeySequence(shortcuts.QKeySequence("Ctrl+Shift+B"))
                editor.save_config()
            finally:
                rude_config_gui.QMessageBox.warning = original
            self.assertEqual(saved, [True])
            self.assertEqual(Path(path).read_text(), before)
            self.assertIn("both use", shown[0])

    def test_reset_button_restores_the_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "gui_config.ini")
            Path(path).write_text("[Shortcuts]\nformat_bold = Ctrl+Shift+B\n")
            parent = QWidget()
            editor = RudeConfigGui(parent, path, lambda: None)
            editor.reset_shortcuts()
            entry = editor.entries[("Shortcuts", "format_bold")]
            self.assertEqual(entry.keySequence().toString(), "Ctrl+B")


if __name__ == "__main__":
    unittest.main()
