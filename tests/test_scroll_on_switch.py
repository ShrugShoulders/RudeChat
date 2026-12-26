import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtGui import QTextCharFormat
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Components.rude_text_browser import RudeTextBrowser
    from rudechat4.rude_gui import RudeGui
except ImportError:  # GUI dependencies are missing
    RudeGui = None


def lines(count):
    return [(f"line {i}\n", QTextCharFormat()) for i in range(count)]


@unittest.skipIf(RudeGui is None, "GUI dependencies are missing")
class ScrollOnSwitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def view(self):
        box = RudeTextBrowser()
        box.resize(300, 100)
        box.show()
        self.app.processEvents()
        gui = SimpleNamespace(chat_box=box, display_generation=1, pinned_generation=None)
        gui.tag_text = lambda text: RudeGui.tag_text(gui, text)
        gui.insert_and_scroll = lambda: RudeGui.insert_and_scroll(gui)
        gui.scroll_to_end = lambda: RudeGui.scroll_to_end(gui)
        self.addCleanup(box.close)
        return gui

    @staticmethod
    def at_bottom(gui):
        bar = gui.chat_box.verticalScrollBar()
        return bar.value() == bar.maximum()

    def test_without_the_pin_a_switched_view_stays_at_the_top(self):
        gui = self.view()
        RudeGui.handle_decoded_text(gui, lines(300), 1)
        self.assertEqual(gui.chat_box.verticalScrollBar().value(), 0)

    def test_pinned_view_follows_every_chunk_to_the_bottom(self):
        gui = self.view()
        gui.pinned_generation = 1
        RudeGui.handle_decoded_text(gui, lines(300), 1)
        self.assertTrue(self.at_bottom(gui))
        self.assertGreater(gui.chat_box.verticalScrollBar().maximum(), 0)
        RudeGui.handle_decoded_text(gui, lines(300), 1)
        self.assertTrue(self.at_bottom(gui))

    def test_the_pin_is_released_when_the_batch_ends(self):
        gui = self.view()
        gui.pinned_generation = 1
        RudeGui.handle_decoded_text(gui, lines(300), 1)
        RudeGui.release_pinned_view(gui, 1)
        self.assertIsNone(gui.pinned_generation)
        self.assertTrue(self.at_bottom(gui))

    def test_after_release_a_reader_scrolled_up_is_left_alone(self):
        gui = self.view()
        gui.pinned_generation = 1
        RudeGui.handle_decoded_text(gui, lines(300), 1)
        RudeGui.release_pinned_view(gui, 1)
        gui.chat_box.verticalScrollBar().setValue(0)
        RudeGui.handle_decoded_text(gui, lines(3), 1)
        self.assertEqual(gui.chat_box.verticalScrollBar().value(), 0)

    def test_a_batch_from_an_earlier_switch_does_not_release_the_new_pin(self):
        gui = self.view()
        gui.display_generation = 2
        gui.pinned_generation = 2
        RudeGui.release_pinned_view(gui, 1)
        self.assertEqual(gui.pinned_generation, 2)

    def test_a_batch_requested_before_a_clear_is_dropped(self):
        gui = self.view()
        gui.clear_text_widget = lambda: RudeGui.clear_text_widget(gui)
        RudeGui.handle_decoded_text(gui, lines(3), 1)
        gui.clear_text_widget()
        self.assertEqual(gui.display_generation, 2)
        RudeGui.handle_decoded_text(gui, lines(3), 1)
        self.assertEqual(gui.chat_box.toPlainText(), "")

    def test_clearing_the_chat_window_discards_pending_batches(self):
        gui = self.view()
        gui.clear_text_widget = lambda: RudeGui.clear_text_widget(gui)
        gui.irc_client = SimpleNamespace(current_channel="#x", server="s", channel_messages={})
        RudeGui.clear_chat_window(gui)
        self.assertEqual(gui.display_generation, 2)
        self.assertEqual(gui.irc_client.channel_messages, {"s": {"#x": []}})

    def test_no_view_is_cleared_without_bumping_the_generation(self):
        import inspect
        # RudeGui's methods are spread over it and the mixins it is built from.
        source = "".join(inspect.getsource(part) for part in RudeGui.__mro__ if part.__module__.startswith("rudechat4"))
        self.assertEqual(source.count("self.chat_box.clear()"), 1)  # only clear_text_widget does it


if __name__ == "__main__":
    unittest.main()
