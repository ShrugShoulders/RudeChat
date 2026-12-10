import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QTextCharFormat, QTextCursor
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Components.rude_text_browser import RudeTextBrowser
except ImportError:  # GUI dependencies are missing
    RudeTextBrowser = None


@unittest.skipIf(RudeTextBrowser is None, "GUI dependencies are missing")
class LinkHitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def browser(self):
        view = RudeTextBrowser()
        view.resize(600, 200)
        view.show()
        cursor = view.textCursor()
        cursor.insertText("see ")
        link = QTextCharFormat()
        link.setAnchor(True)
        link.setAnchorHref("https://example.com/")
        cursor.insertText("example.com", link)
        cursor.insertText("\nnext line\n")
        self.app.processEvents()
        self.addCleanup(view.close)
        return view

    def point_in(self, view, position):
        """The centre of the character at a document position, in viewport coordinates."""
        cursor = QTextCursor(view.document())
        cursor.setPosition(position)
        rect = view.cursorRect(cursor)
        return QPoint(rect.x() + 3, rect.y() + rect.height() // 2)

    def test_the_link_text_is_a_link(self):
        view = self.browser()
        point = self.point_in(view, 8)  # inside "example.com"
        self.assertEqual(view.get_anchor_at(point), "https://example.com/")
        self.assertTrue(view.is_anchor_at(point))

    def test_text_before_the_link_is_not(self):
        view = self.browser()
        self.assertIsNone(view.get_anchor_at(self.point_in(view, 1)))

    def test_empty_space_to_the_right_of_the_link_line_is_not(self):
        view = self.browser()
        link_end = view.cursorRect(self._cursor_at(view, 15))
        point = QPoint(view.viewport().width() - 20, link_end.y() + link_end.height() // 2)
        self.assertFalse(view.is_anchor_at(point))
        self.assertIsNone(view.get_anchor_at(point))

    def test_a_click_beside_the_link_opens_nothing(self):
        from rudechat4.Components import rude_text_browser
        from PyQt6.QtCore import Qt, QEvent, QPointF
        from PyQt6.QtGui import QMouseEvent
        view = self.browser()
        opened = []
        original = rude_text_browser.webbrowser.open
        rude_text_browser.webbrowser.open = lambda url: opened.append(url)
        try:
            link_end = view.cursorRect(self._cursor_at(view, 15))
            for point, expected in ((QPoint(view.viewport().width() - 20, link_end.y() + 5), []),
                                    (self.point_in(view, 8), ["https://example.com/"])):
                opened.clear()
                event = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(point), Qt.MouseButton.LeftButton,
                                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
                view.mousePressEvent(event)
                self.assertEqual(opened, expected)
        finally:
            rude_text_browser.webbrowser.open = original

    @staticmethod
    def _cursor_at(view, position):
        cursor = QTextCursor(view.document())
        cursor.setPosition(position)
        return cursor


if __name__ == "__main__":
    unittest.main()
