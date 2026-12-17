"""Password masking for more services, a plain-text channel label, and a link pattern that stays fast."""
import re
import time
import unittest

from test_capabilities import RudeChatClient
from rudechat4.Util import rude_formatter


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class MoreServices(unittest.TestCase):
    def hidden(self, line):
        return RudeChatClient.hide_secrets(line)

    def test_quakenet_undernet_and_short_service_names_are_hidden(self):
        for line in ("PRIVMSG Q@CServe.quakenet.org :AUTH user pw",
                     "PRIVMSG X@channels.undernet.org :LOGIN user pw",
                     "PRIVMSG NS :IDENTIFY pw", "PRIVMSG cs :IDENTIFY #x pw", "PRIVMSG Q :AUTH user pw",
                     "PRIVMSG X :LOGIN user pw", "NOTICE NickServ :IDENTIFY pw"):
            with self.subTest(line=line):
                target = line.split(" ")[1]
                self.assertEqual(self.hidden(line), f"{line.split(' ')[0]} {target} :<hidden>")

    def test_any_nick_at_server_target_is_a_service(self):
        self.assertEqual(self.hidden("PRIVMSG Whoever@some.server.net :secret"), "PRIVMSG Whoever@some.server.net :<hidden>")

    def test_ordinary_messages_are_left_alone(self):
        for line in ("PRIVMSG bob :hello there", "PRIVMSG #chan :hi", "PRIVMSG @#chan :hi ops", "PRIVMSG +#chan :hi",
                     "PRIVMSG alex :AUTH is a word"):
            with self.subTest(line=line):
                self.assertEqual(self.hidden(line), line)

    def test_the_text_a_user_sees_and_stores_is_hidden_too(self):
        client = RudeChatClient.__new__(RudeChatClient)
        self.assertEqual(client.visible_text("Q@CServe.quakenet.org", "AUTH user pw"), "<hidden>")
        self.assertEqual(client.visible_text("bob", "hello"), "hello")


class LinkPattern(unittest.TestCase):
    def test_a_long_run_of_letters_is_fast(self):
        for size in (16000, 64000):
            started = time.monotonic()
            self.assertEqual(rude_formatter.URL_PATTERN.findall("a" * size), [])
            self.assertLess(time.monotonic() - started, 0.1)

    def test_links_are_still_found(self):
        pattern = rude_formatter.URL_PATTERN
        self.assertEqual(pattern.findall("see http://a.b/c."), ["http://a.b/c"])
        self.assertEqual(pattern.findall("(https://x.org/a_(b))"), ["https://x.org/a_(b)"])
        self.assertEqual(pattern.findall("go to http://a.b and www.c.d!"), ["http://a.b", "www.c.d"])
        self.assertEqual(pattern.findall("ftp://h/p?q=1, ok"), ["ftp://h/p?q=1"])

    def test_a_link_in_the_middle_of_a_word_is_not_one(self):
        self.assertEqual(rude_formatter.URL_PATTERN.findall("awww.example.com"), [])


class Limits(unittest.TestCase):
    def test_the_dcc_chat_line_limit_is_small(self):
        from rudechat4.Client import rude_dcc
        self.assertLessEqual(rude_dcc.CHAT_LINE_LIMIT, 2048)
        self.assertGreater(rude_dcc.CHAT_LINE_LIMIT, rude_dcc.MAX_CHAT_LINE)


class ChannelLabel(unittest.TestCase):
    def test_the_label_is_plain_text(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QLabel
        from PyQt6.QtCore import Qt
        path = os.path.join(os.path.dirname(__file__), "..", "src", "rudechat4", "GUI", "gui_layout.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        self.assertRegex(source, r"self\.id_label\.setTextFormat\(Qt\.TextFormat\.PlainText\)")
        self.app = QApplication.instance() or QApplication([])
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText("#<img\xa0src=//host/a.png>")
        self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(label.text(), "#<img\xa0src=//host/a.png>")


if __name__ == "__main__":
    unittest.main()
