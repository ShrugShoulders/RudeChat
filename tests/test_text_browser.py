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


@unittest.skipIf(RudeTextBrowser is None, "GUI dependencies are missing")
class LineCapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = RudeTextBrowser()
        self.view.resize(600, 400)
        self.view.show()
        self.addCleanup(self.view.close)

    def add(self, first, count):
        with self.view.keeping_place():
            cursor = QTextCursor(self.view.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText("".join(f"line {number}\n" for number in range(first, first + count)))
        self.app.processEvents()

    def top_line(self):
        return self.view.cursorForPosition(QPoint(5, 8)).block().text()

    def test_only_the_newest_lines_are_kept(self):
        self.add(0, RudeTextBrowser.MAX_LINES + 50)
        lines = self.view.toPlainText().splitlines()
        self.assertEqual(len(lines), RudeTextBrowser.MAX_LINES)
        self.assertEqual((lines[0], lines[-1]), ("line 50", f"line {RudeTextBrowser.MAX_LINES + 49}"))

    def test_a_scrolled_up_reader_keeps_their_place_as_old_lines_drop(self):
        self.add(0, RudeTextBrowser.MAX_LINES)
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        reading = self.top_line()
        self.add(RudeTextBrowser.MAX_LINES, 40)
        self.assertEqual(self.top_line(), reading)

    def test_a_view_at_the_bottom_is_left_as_far_behind_as_with_no_cap(self):
        def gap(view):
            self.view = view
            view.resize(600, 400)
            view.show()
            self.add(0, RudeTextBrowser.MAX_LINES)
            bar = view.verticalScrollBar()
            bar.setValue(bar.maximum())
            self.add(RudeTextBrowser.MAX_LINES, 1)
            return bar.maximum() - bar.value()

        uncapped = RudeTextBrowser()
        uncapped.document().setMaximumBlockCount(0)
        self.addCleanup(uncapped.close)
        self.assertEqual(gap(self.view), gap(uncapped))


if __name__ == "__main__":
    unittest.main()
