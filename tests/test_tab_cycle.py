"""Tab completion cycles through every match. No window is shown.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QLineEdit, QListWidget

from rudechat4.Components.rude_input_filters import TabEventFilter
from test_capabilities import RudeChatClient

app = QApplication.instance() or QApplication([])


class TabCycle(unittest.TestCase):
    def setUp(self):
        self.field = QLineEdit()
        self.users = QListWidget()
        for name in ("@alice", "+alan", "bob", "Albert", "alice"):
            self.users.addItem(name)
        self.tab = TabEventFilter(self.field, self.users, lambda: SimpleNamespace(mode_values=["@", "+"]), lambda: ":")

    def type(self, text):
        self.field.setText(text)
        self.field.setCursorPosition(len(text))

    def press(self, step=1):
        self.tab.handle_tab_complete(step=step)
        return self.field.text()

    def test_one_match_completes_and_does_not_cycle(self):
        self.type("bo")
        self.assertEqual(self.press(), "bob: ")
        self.assertIsNone(self.tab.last)
        self.assertEqual(self.press(), "bob: ")

    def test_each_tab_shows_the_next_match_and_wraps(self):
        self.type("al")
        self.assertEqual([self.press() for _ in range(4)], ["alice: ", "alan: ", "Albert: ", "alice: "])

    def test_a_name_listed_twice_is_one_match(self):
        self.type("ali")
        self.assertEqual([self.press() for _ in range(2)], ["alice: ", "alice: "])

    def test_shift_tab_goes_back(self):
        self.type("al")
        self.press()
        self.press()
        self.assertEqual(self.press(step=-1), "alice: ")
        self.assertEqual(self.press(step=-1), "Albert: ")

    def test_mid_line_names_get_a_space_not_the_terminator(self):
        self.type("hi al")
        self.assertEqual([self.press() for _ in range(2)], ["hi alice ", "hi alan "])

    def test_text_after_the_cursor_is_kept(self):
        self.field.setText("al there")
        self.field.setCursorPosition(2)
        self.assertEqual(self.press(), "alice:  there")
        self.assertEqual(self.press(), "alan:  there")

    def test_editing_starts_a_fresh_completion(self):
        self.type("al")
        self.press()
        self.type("b")
        self.assertFalse(self.tab.cycling())
        self.assertEqual(self.press(), "bob: ")

    def test_moving_the_cursor_ends_the_cycle(self):
        self.type("al")
        self.press()
        self.field.setCursorPosition(1)
        self.assertFalse(self.tab.cycling())

    def test_commands_cycle_too(self):
        self.type("/ba")
        self.assertEqual([self.press() for _ in range(4)], ["/back ", "/banlist ", "/ban ", "/back "])

    def test_recent_speakers_come_first(self):
        client = SimpleNamespace(mode_values=["@", "+"], current_channel="#Chat", recent_speakers={"#chat": ["Albert", "alan"]},
                                 casefold=str.lower)
        self.tab.get_client = lambda: client
        self.type("al")
        self.assertEqual([self.press() for _ in range(4)], ["Albert: ", "alan: ", "alice: ", "Albert: "])

    def test_other_channels_speakers_do_not_count(self):
        client = SimpleNamespace(mode_values=["@", "+"], current_channel="#other", recent_speakers={"#chat": ["Albert"]},
                                 casefold=str.lower)
        self.tab.get_client = lambda: client
        self.type("al")
        self.assertEqual(self.press(), "alice: ")

    def test_no_match_changes_nothing(self):
        self.type("zz")
        self.assertEqual(self.press(), "zz")


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Speakers(unittest.TestCase):
    def client(self):
        client = RudeChatClient.__new__(RudeChatClient)
        client.casemapping = "rfc1459"
        client.recent_speakers = {}
        return client

    def test_the_latest_speaker_is_first_and_listed_once(self):
        client = self.client()
        for nick in ("alice", "bob", "Alice"):
            client.note_speaker("#Chat", nick)
        self.assertEqual(client.recent_speakers, {"#chat": ["Alice", "bob"]})

    def test_the_list_is_capped(self):
        client = self.client()
        for number in range(80):
            client.note_speaker("#chat", f"user{number}")
        self.assertEqual(len(client.recent_speakers["#chat"]), client.RECENT_SPEAKERS)
        self.assertEqual(client.recent_speakers["#chat"][0], "user79")


if __name__ == "__main__":
    unittest.main()
