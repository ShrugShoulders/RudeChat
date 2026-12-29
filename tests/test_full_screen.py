"""Things full screen shows up: restoring the window, a chat view that changes width, and the shutdown window."""
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget
    from rudechat4.Components.rude_text_browser import RudeTextBrowser
    from rudechat4.GUI.gui_tray import TrayMixin
    from rudechat4.GUI.rude_shutdown import RudeShutdown
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


class QtCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def shown(self, widget):
        self.addCleanup(widget.close)
        widget.show()
        self.app.processEvents()
        return widget


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Restore(QtCase):
    def restored(self, state):
        window = self.shown(QMainWindow())
        window.setWindowState(state)
        self.app.processEvents()
        TrayMixin.restore_from_tray(types.SimpleNamespace(master=window))
        self.app.processEvents()
        return window

    def test_a_full_screen_window_stays_full_screen(self):
        self.assertTrue(self.restored(Qt.WindowState.WindowFullScreen).isFullScreen())

    def test_a_maximised_window_stays_maximised(self):
        self.assertTrue(self.restored(Qt.WindowState.WindowMaximized).isMaximized())

    def test_a_minimised_window_comes_back(self):
        window = self.restored(Qt.WindowState.WindowMinimized | Qt.WindowState.WindowMaximized)
        self.assertFalse(window.isMinimized())
        self.assertTrue(window.isMaximized())


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class ChatViewResize(QtCase):
    def chat(self):
        view = RudeTextBrowser()
        view.resize(1400, 600)
        self.shown(view)
        for number in range(RudeTextBrowser.MAX_LINES):
            view.append(f"line {number} " + "word " * 30)
        self.app.processEvents()
        return view

    def resize(self, view, width, height=600):
        view.resize(width, height)
        self.app.processEvents()

    def test_a_view_at_the_bottom_stays_there_when_it_gets_narrower_or_shorter(self):
        view = self.chat()
        bar = view.verticalScrollBar()
        bar.setValue(bar.maximum())
        for width, height in ((600, 600), (1400, 600), (500, 300)):
            self.resize(view, width, height)
            self.assertEqual(bar.value(), bar.maximum(), f"{width}x{height}")

    def test_a_view_scrolled_back_is_not_pulled_to_the_bottom(self):
        view = self.chat()
        bar = view.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        self.resize(view, 600)
        self.assertLess(bar.value(), bar.maximum() - 20)


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class ShutdownWindow(QtCase):
    def test_the_main_window_is_left_as_it_was(self):
        window = QMainWindow()
        contents = QWidget()
        window.setCentralWidget(contents)
        window.resize(900, 700)
        self.shown(window)
        before = contents.geometry()
        # The longest goodbye, which makes the window wider than its usual 200
        with mock.patch("random.choice", lambda messages: max(messages, key=len)):
            closing = self.shown(RudeShutdown(contents))
        self.assertEqual(contents.geometry(), before)
        middle = contents.screen().geometry().center()
        self.assertLessEqual((closing.geometry().center() - middle).manhattanLength(), 4)


if __name__ == "__main__":
    unittest.main()
