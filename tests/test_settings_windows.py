import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtWidgets import QApplication, QWidget
    from rudechat4.rude_gui import RudeGui
except ImportError:  # GUI dependencies are missing
    RudeGui = None


@unittest.skipIf(RudeGui is None, "GUI dependencies are missing")
class SettingsWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_an_open_window_is_raised_instead_of_replaced(self):
        for method, attribute in ((RudeGui.open_gui_config_window, "gui_settings_window"),
                                  (RudeGui.open_client_config_window, "server_settings_window")):
            window = QWidget()
            window.show()
            self.addCleanup(window.close)
            fake = SimpleNamespace(**{attribute: window})
            method(fake)
            self.assertIs(getattr(fake, attribute), window)

    def test_the_two_windows_use_separate_attributes(self):
        # Neither method may store its window in a shared attribute again.
        import inspect
        for method in (RudeGui.open_gui_config_window, RudeGui.open_client_config_window):
            self.assertNotIn("self.main_window", inspect.getsource(method))


if __name__ == "__main__":
    unittest.main()
