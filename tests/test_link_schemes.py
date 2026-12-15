import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from rudechat4.Util.rude_formatter import openable_url

try:
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Util.rude_formatter import RudeFormatter
    from rudechat4.Components import rude_text_browser, rude_topic_label
    from rudechat4.Components.rude_text_browser import RudeTextBrowser
    from rudechat4.Components.rude_topic_label import RudeTopicLabel
except ImportError:
    RudeFormatter = None

BAD = ("file:///etc/passwd", "smb://host/share", "ms-msdt://x", "javascript://x", "vscode://x", "FILE:///x", "tel://1")
GOOD = ("http://a.b/", "https://a.b/x?y=1", "ftp://a.b", "ftps://a.b", "HTTPS://A.B")


class Helper(unittest.TestCase):
    def test_bad_schemes_are_refused(self):
        for url in BAD:
            self.assertIsNone(openable_url(url), url)

    def test_web_schemes_open_unchanged(self):
        for url in GOOD:
            self.assertEqual(openable_url(url), url)

    def test_www_gets_http(self):
        self.assertEqual(openable_url("www.example.com/a"), "http://www.example.com/a")

    def test_other_text_is_refused(self):
        for url in ("", "example.com", "httpx://a", "//a.b", "rudechat-join:#x"):
            self.assertIsNone(openable_url(url), url)


@unittest.skipIf(RudeFormatter is None, "GUI dependencies are missing")
class Where(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_chat_does_not_link_a_file_url(self):
        style = SimpleNamespace(chat_font_family="Courier", chat_font_size=12, window_bg="#000000",
                                window_fg="#ffffff", url_color="#0000ff")
        formatter = RudeFormatter(style)
        runs = formatter.link_runs([("see file:///etc/passwd and https://ok.example/", formatter.decoder("x")[0][1])])
        links = [fmt.anchorHref() for _, fmt in runs if fmt.isAnchor()]
        self.assertEqual(links, ["https://ok.example/"])

    def test_clicking_a_bad_link_in_chat_opens_nothing(self):
        view = RudeTextBrowser()
        for url, expected in (("file:///etc/passwd", []), ("https://ok.example/", ["https://ok.example/"])):
            opened = []
            with patch.object(rude_text_browser.webbrowser, "open", opened.append), \
                 patch.object(view, "is_anchor_at", return_value=True), \
                 patch.object(view, "get_anchor_at", return_value=url):
                from PyQt6.QtCore import Qt, QEvent, QPointF
                from PyQt6.QtGui import QMouseEvent
                view.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(1, 1), Qt.MouseButton.LeftButton,
                                                 Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            self.assertEqual(opened, expected, url)

    def test_topic_click_refuses_a_bad_link(self):
        label = RudeTopicLabel.__new__(RudeTopicLabel)
        for url, expected in (("smb://h/s", []), ("www.ok.example", ["http://www.ok.example"])):
            opened = []
            with patch.object(rude_topic_label.webbrowser, "open", opened.append):
                RudeTopicLabel.open_link(label, url)
            self.assertEqual(opened, expected, url)


if __name__ == "__main__":
    unittest.main()
