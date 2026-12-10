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
    from rudechat4.GUI import rude_colours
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


if __name__ == "__main__":
    unittest.main()
