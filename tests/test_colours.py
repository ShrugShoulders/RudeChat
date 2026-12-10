import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtWidgets import QApplication
    from rudechat4.GUI import nick_editor, rude_colours
    from rudechat4.GUI.nick_editor import NickEditor
    from rudechat4.GUI.rude_colours import RudeColours
except ImportError:  # GUI dependencies are missing
    RudeColours = None


@unittest.skipIf(RudeColours is None, "GUI dependencies are missing")
class NicknameColours(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, colours):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "nickname_colours.json")
        Path(path).write_text(json.dumps(colours))
        window = RudeColours(lambda: None)
        window.colors_json_path = path
        window.load_color_options()
        window.update_list()
        self.addCleanup(window.close)
        return window, path

    @staticmethod
    def saved(path):
        return json.loads(Path(path).read_text())

    def test_adding_while_a_row_is_selected_keeps_that_row(self):
        window, path = self.window({"alice": "#111111"})
        window.selectedKey = "alice"
        window.add_option()
        window.editor.callback("bob", "#222222")
        self.assertEqual(self.saved(path), {"alice": "#111111", "bob": "#222222"})
        self.addCleanup(window.editor.close)

    def test_adding_with_nothing_selected(self):
        window, path = self.window({"alice": "#111111"})
        window.add_option()
        window.editor.callback("bob", "#222222")
        self.assertEqual(self.saved(path), {"alice": "#111111", "bob": "#222222"})
        self.addCleanup(window.editor.close)

    def test_editing_changes_only_that_colour(self):
        window, path = self.window({"alice": "#111111", "bob": "#222222"})
        window.save_changes("alice", "#333333")
        self.assertEqual(self.saved(path), {"alice": "#333333", "bob": "#222222"})

    def test_adding_a_name_that_exists_is_refused(self):
        window, path = self.window({"alice": "#111111"})
        shown = []
        original = rude_colours.QMessageBox.warning
        rude_colours.QMessageBox.warning = lambda *args, **kwargs: shown.append(args[2])
        try:
            window.add_option()
            window.editor.callback("alice", "#999999")
        finally:
            rude_colours.QMessageBox.warning = original
            window.editor.close()
        self.assertEqual(self.saved(path), {"alice": "#111111"})
        self.assertIn("already exists", shown[0])

    def test_blank_values_save_nothing(self):
        window, path = self.window({"alice": "#111111"})
        window.save_changes("  ", "#222222")
        window.save_changes("bob", " ")
        self.assertEqual(self.saved(path), {"alice": "#111111"})


@unittest.skipIf(RudeColours is None, "GUI dependencies are missing")
class NickEditorColour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def editor(self, colour="#123456"):
        saved = []
        editor = NickEditor(lambda nick, value: saved.append((nick, value)), "alice", colour)
        self.addCleanup(editor.close)
        return editor, saved

    def pick(self, editor, result):
        original = nick_editor.QColorDialog.getColor
        nick_editor.QColorDialog.getColor = lambda *args, **kwargs: result
        try:
            editor.pick_colour()
        finally:
            nick_editor.QColorDialog.getColor = original

    def test_cancelling_the_picker_keeps_the_colour(self):
        from PyQt6.QtGui import QColor
        editor, _ = self.editor()
        self.pick(editor, QColor())  # What the dialog returns when it is cancelled
        self.assertEqual(editor.color_input.text(), "#123456")

    def test_a_chosen_colour_is_used(self):
        from PyQt6.QtGui import QColor
        editor, _ = self.editor()
        self.pick(editor, QColor("#abcdef"))
        self.assertEqual(editor.color_input.text(), "#abcdef")

    def test_a_valid_colour_is_saved(self):
        editor, saved = self.editor(" blue ")
        editor.save()
        self.assertEqual(saved, [("alice", "blue")])

    def test_an_unreadable_colour_is_refused(self):
        editor, saved = self.editor("bluee")
        shown = []
        original = nick_editor.QMessageBox.warning
        nick_editor.QMessageBox.warning = lambda *args, **kwargs: shown.append(args[2])
        try:
            editor.save()
        finally:
            nick_editor.QMessageBox.warning = original
        self.assertEqual(saved, [])
        self.assertIn("isn't a colour", shown[0])


if __name__ == "__main__":
    unittest.main()
