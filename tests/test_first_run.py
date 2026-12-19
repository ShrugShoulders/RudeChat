"""The first-run window: Start Client carries on, and closing it any other way quits instead of connecting."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton
    from rudechat4.GUI import rude_first_run
    from rudechat4.Util import config_store
    from settings_helper import temporary_settings
    IMPORT_ERROR = None
except ImportError as e:  # GUI dependencies are missing
    IMPORT_ERROR = e

DEFAULTS = Path(__file__).resolve().parent.parent / "src" / "rudechat4" / "DefaultConfig"


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class FirstRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        temporary_settings(self, self.folder)
        shutil.copytree(DEFAULTS, self.folder, dirs_exist_ok=True)
        config_store.initialise()
        patch = mock.patch.object(rude_first_run, "G_CONFIG_DIR", self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        warning = mock.patch.object(QMessageBox, "warning")
        warning.start()
        self.addCleanup(warning.stop)
        self.first_run = rude_first_run.FirstRun(self.app)
        self.marker = Path(self.folder) / "first_run.txt"

    def run_window(self, action):
        """Open the window, with ``action(window)`` standing in for the user while the loop would be running."""
        def fake_exec(*args):
            action(self.first_run.main_window)
            return 0
        with mock.patch.object(self.app, "exec", fake_exec):
            return self.first_run.open_client_config_window()

    def press_start(self, window):
        next(b for b in window.findChildren(QPushButton) if b.text() == "Start Client").click()
        QTest.qWait(400)   # The window closes itself a moment after a save

    def test_closing_the_window_without_start_client_says_to_quit(self):
        result = self.run_window(lambda window: window.close())
        self.assertFalse(result)

    def test_nothing_is_recorded_so_the_window_comes_back(self):
        self.run_window(lambda window: window.close())
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.first_run.first_run_detect, 0)
        self.assertEqual(rude_first_run.FirstRun(self.app).first_run_detect, 0)

    def test_start_client_carries_on_and_records_the_first_run(self):
        result = self.run_window(self.press_start)
        self.assertTrue(result)
        self.assertEqual(self.marker.read_text(), "1")
        self.assertEqual(self.first_run.first_run_detect, 1)

    def test_no_server_files_is_not_a_back_out(self):
        with mock.patch.object(config_store, "server_names", return_value=[]):
            self.assertTrue(self.first_run.open_client_config_window())


if __name__ == "__main__":
    unittest.main()
