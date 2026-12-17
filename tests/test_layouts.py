"""Built-in and saved window layouts on the Appearance tab."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox, QWidget
    from rudechat4.GUI.settings_window import AppearancePage
    from rudechat4.Util import config_store, layouts
    from settings_helper import save, temporary_settings
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Layouts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def page(self):
        temporary_settings(self)
        save(config_store.APP, (Path(config_store.__file__).parents[1] / "DefaultConfig" / "gui_config.ini").read_text())
        window = QWidget()
        window.mark = lambda page, dirty: None
        return AppearancePage(window)

    def field(self, page, option):
        return page.form.raw_values()["Layout", option]

    def test_choosing_a_layout_fills_the_fields_and_leaves_the_theme(self):
        page = self.page()
        self.assertEqual(page.layouts.box.currentText(), "Classic")
        page.layouts.use("Minimal")
        self.assertEqual(page.layouts.box.currentText(), "Minimal")
        self.assertEqual((self.field(page, "side_pane"), self.field(page, "show_topic")), ("hidden", "False"))
        self.assertEqual(page.themes.box.currentText(), "RudeChat Dark")
        self.assertTrue(page.is_dirty())
        page.revert()
        self.assertEqual(page.layouts.box.currentText(), "Classic")

    def test_saving_and_deleting_your_own_layout(self):
        page = self.page()
        page.layouts.use("Split")
        page.form.entries["Layout", "show_topic"].setChecked(False)
        self.assertEqual(page.layouts.box.currentText(), "Custom")
        with mock.patch.object(QInputDialog, "getText", return_value=("Mine", True)):
            page.layouts.save()
        self.assertEqual(page.layouts.box.currentText(), "Mine")
        written = json.loads((Path(layouts.LAYOUT_STORE.folder()) / "Mine.json").read_text())
        self.assertEqual((written["layout"]["side_pane"], written["layout"]["show_topic"]), ("split", False))
        page.revert()
        page.layouts.use("Mine")
        self.assertEqual(self.field(page, "show_topic"), "False")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.layouts.delete()
        self.assertEqual(layouts.LAYOUT_STORE.own(), {})

    def test_a_shared_file_with_a_bad_value_is_skipped(self):
        temporary_settings(self)
        folder = Path(layouts.LAYOUT_STORE.folder())
        folder.mkdir()
        files = {"good": {"name": "Friend", "layout": {"channel_list": "below"}},
                 "choice": {"name": "Odd", "layout": {"side_pane": "top"}},
                 "switch": {"name": "Text", "layout": {"show_topic": "yes"}},
                 "built": {"name": "classic", "layout": {"side_pane": "left"}}}
        for stem, data in files.items():
            (folder / f"{stem}.json").write_text(json.dumps(data))
        with self.assertLogs(level="WARNING"):
            found = layouts.LAYOUT_STORE.own()
        self.assertEqual(list(found), ["Friend"])
        self.assertEqual(found["Friend"]["Layout", "channel_list"], "below")


if __name__ == "__main__":
    unittest.main()
