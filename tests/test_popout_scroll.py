"""A pop-out follows new lines only while it is scrolled to the bottom."""
import os
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtGui import QTextCharFormat
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Components.rude_text_browser import RudeTextBrowser
    from rudechat4.GUI.rude_popout import RudePopout
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class PopoutScroll(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        ui = self.ui = types.SimpleNamespace(display_text=RudeTextBrowser())
        ui.formatter = types.SimpleNamespace(decode_message=lambda text: [(text, QTextCharFormat())])
        ui.tag_text = lambda runs: RudePopout.tag_text(ui, runs)
        ui.insert_and_scroll = lambda: RudePopout.insert_and_scroll(ui)
        ui.display_text.resize(300, 120)
        ui.display_text.show()
        self.addCleanup(ui.display_text.close)
        for number in range(60):
            self.add(f"line {number}")
        self.bar = ui.display_text.verticalScrollBar()

    def add(self, text):
        RudePopout.insert_text(self.ui, text)
        self.app.processEvents()

    def test_at_the_bottom_it_follows(self):
        self.assertGreater(self.bar.maximum(), 0)
        self.add("a long line " * 60)
        self.assertEqual(self.bar.value(), self.bar.maximum())

    def test_scrolled_up_it_stays_put(self):
        self.bar.setValue(10)
        self.add("new")
        self.assertEqual(self.bar.value(), 10)
        self.bar.setValue(self.bar.maximum())
        self.add("newer")
        self.assertEqual(self.bar.value(), self.bar.maximum())


if __name__ == "__main__":
    unittest.main()
