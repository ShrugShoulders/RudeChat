import asyncio
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Client import rude_ircutil as u
from rudechat4.Util.send_limiter import SendLimiter

try:
    from PyQt6.QtCore import QMimeData
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Components.rude_message_entry import RudeMessageEntry
    from rudechat4.rude_gui import RudeGui
except ImportError:  # GUI dependencies are missing
    RudeMessageEntry = None


class SplitInputLines(unittest.TestCase):
    def test_every_kind_of_line_break_ends_a_line(self):
        self.assertEqual(u.split_input_lines("a\nb\r\nc\rd"), ["a", "b", "c", "d"])

    def test_blank_lines_are_dropped(self):
        self.assertEqual(u.split_input_lines("a\n\n  \r\nb\n"), ["a", "b"])

    def test_italic_and_strike_codes_are_not_line_breaks(self):
        self.assertEqual(u.split_input_lines("a\x1db\x1ec"), ["a\x1db\x1ec"])


@unittest.skipIf(RudeMessageEntry is None, "GUI dependencies are missing")
class Entry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def entry(self):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        return entry

    def paste(self, entry, text):
        mime = QMimeData()
        mime.setText(text)
        entry.insertFromMimeData(mime)

    def test_a_paste_keeps_its_line_breaks(self):
        entry = self.entry()
        self.paste(entry, "one\r\ntwo\rthree\nfour")
        self.assertEqual(entry.lines(), ["one", "two", "three", "four"])

    def test_a_single_line_is_one_line(self):
        entry = self.entry()
        entry.setText("hello there")
        self.assertEqual(entry.lines(), ["hello there"])

    def test_the_box_grows_for_several_lines_up_to_a_limit(self):
        entry = self.entry()
        one = entry.height()
        self.paste(entry, "a\nb\nc")
        self.assertGreater(entry.height(), one)
        self.paste(entry, "\n".join("x" * 10))
        self.assertEqual(entry.height(), self.entry_height_for(RudeMessageEntry.MAX_LINES))
        entry.clear()
        self.assertEqual(entry.height(), one)

    def entry_height_for(self, count):
        entry = self.entry()
        entry.setText("\n".join("x" * count))
        return entry.height()

    def test_a_selection_across_lines_comes_back_with_plain_breaks(self):
        entry = self.entry()
        entry.setText("ab\ncd")
        entry.selectAll()
        self.assertEqual(entry.selectedText(), "ab\ncd")


@unittest.skipIf(RudeMessageEntry is None, "GUI dependencies are missing")
class Enter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def gui(self, fail_on=None):
        sent = []

        async def command_parser(line):
            sent.append(line)
            client.user_send_failed = line == fail_on

        client = SimpleNamespace(command_parser=command_parser, user_send_failed=False,
                                 send_limiter=SendLimiter(burst=4, interval=0), show_text=lambda *a, **k: None)
        gui = RudeGui.__new__(RudeGui)
        gui.irc_client = client
        gui.entry_history = []
        gui.format_shorthand_enabled = False
        gui.history_index = 0
        gui.scroll_on_channel_click = lambda: None
        gui.text_field = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(gui.text_field.deleteLater)
        return gui, sent

    def test_shorthand_is_sent_as_codes_when_enabled_and_kept_as_typed_in_the_history(self):
        gui, sent = self.gui()
        gui.format_shorthand_enabled = True
        gui.text_field.setText("hi *there*\n/nick *a*")
        asyncio.run(gui.on_enter_key())
        self.assertEqual(sent, ["hi \x02there\x02", "/nick *a*"])
        self.assertEqual(gui.entry_history, ["hi *there*", "/nick *a*"])

    def test_shorthand_is_not_converted_when_off(self):
        gui, sent = self.gui()
        gui.text_field.setText("hi *there*")
        asyncio.run(gui.on_enter_key())
        self.assertEqual(sent, ["hi *there*"])

    def test_each_pasted_line_is_sent_on_its_own(self):
        gui, sent = self.gui()
        gui.text_field.setText("hello\nworld\n/me waves")
        asyncio.run(gui.on_enter_key())
        self.assertEqual(sent, ["hello", "world", "/me waves"])
        self.assertEqual(gui.text_field.text(), "")
        self.assertEqual(gui.entry_history, ["hello", "world", "/me waves"])

    def test_a_failed_line_and_the_rest_go_back_in_the_box(self):
        gui, sent = self.gui(fail_on="two")
        gui.text_field.setText("one\ntwo\nthree")
        asyncio.run(gui.on_enter_key())
        self.assertEqual(sent, ["one", "two"])
        self.assertEqual(gui.text_field.lines(), ["two", "three"])
        self.assertEqual(gui.entry_history, ["one"])

    def test_cancel_stops_the_rest_of_a_paste(self):
        gui, sent = self.gui()
        client = gui.irc_client

        async def command_parser(line):
            sent.append(line)
            if line == "two":
                client.send_limiter.cancel()

        client.command_parser = command_parser
        gui.text_field.setText("one\ntwo\nthree\nfour")
        asyncio.run(gui.on_enter_key())
        self.assertEqual(sent, ["one", "two"])
        self.assertEqual(client.send_limiter.queued, 0)

    def test_a_paste_is_paced_by_the_send_limiter(self):
        from test_send_limiter import limiter
        from test_capabilities import make_client
        gui, _ = self.gui()
        client = make_client(send_burst=2, send_interval_ms=1000)
        client.send_limiter, clock = limiter(burst=2, interval=1.0)
        client.show_text = lambda *a, **k: None

        async def command_parser(line):
            await client.send_user_message(f"PRIVMSG #x :{line}")

        client.command_parser = command_parser
        client.user_send_failed = False
        gui.irc_client = client
        gui.text_field.setText("\n".join(f"line{n}" for n in range(5)))
        asyncio.run(gui.on_enter_key())
        self.assertEqual(client.sent, [f"PRIVMSG #x :line{n}" for n in range(5)])
        self.assertEqual(clock.slept, [1.0, 1.0, 1.0])
        self.assertEqual(client.send_limiter.queued, 0)


if __name__ == "__main__":
    unittest.main()
