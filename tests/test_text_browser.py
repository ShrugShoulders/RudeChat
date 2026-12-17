import os
import sys
import unittest
from unittest import mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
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

    def clicks(self, view):
        seen = []
        view.plainClicked.connect(lambda: seen.append(True))
        return seen

    def test_a_click_off_a_link_is_a_plain_click(self):
        view = self.browser()
        seen = self.clicks(view)
        below = QPoint(view.viewport().width() // 2, view.viewport().height() - 10)
        for point in (self.point_in(view, 1), below):
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.assertEqual(len(seen), 2)

    def test_a_click_on_a_link_or_with_the_right_button_is_not(self):
        view = self.browser()
        seen = self.clicks(view)
        with mock.patch("rudechat4.Components.rude_text_browser.webbrowser.open"):
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=self.point_in(view, 8))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.RightButton, pos=self.point_in(view, 1))
        self.assertEqual(seen, [])

    def test_selecting_text_is_not_a_plain_click(self):
        view = self.browser()
        seen = self.clicks(view)
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=self.point_in(view, 0))
        cursor = view.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(3, QTextCursor.MoveMode.KeepAnchor)
        view.setTextCursor(cursor)  # What dragging does
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=self.point_in(view, 3))
        self.assertEqual(seen, [])

    @staticmethod
    def _cursor_at(view, position):
        cursor = QTextCursor(view.document())
        cursor.setPosition(position)
        return cursor


if __name__ == "__main__":
    unittest.main()
