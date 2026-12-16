"""The emoji filter: which smileys change, which text is left alone, the settings, and the suggestions."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from rudechat4.Util import emoji_filter as ef
from rudechat4.rude_client import RudeChatClient

try:
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Components.rude_message_entry import RudeMessageEntry
    from rudechat4.Components.rude_input_filters import ArrowKeyEventFilter, TabEventFilter
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


class Smileys(unittest.TestCase):
    def test_a_smiley_on_its_own_is_replaced(self):
        for text, want in ((":)", "🙂"), ("hello :)", "hello 🙂"), (":D lol", "😃 lol"), ("a <3 b", "a ❤️ b"),
                           ("ok :-)", "ok 🙂"), ("xD", "😆"), ("it's XD", "it's 😆"), (":P", "😛"),
                           ("<3 </3", "❤️ 💔"), ("hm :/ ok", "hm 😕 ok")):
            with self.subTest(text=text):
                self.assertEqual(ef.convert(text), want)

    def test_trailing_marks_are_kept(self):
        self.assertEqual(ef.convert("really :(?"), "really ☹️?")
        self.assertEqual(ef.convert("ok :)."), "ok 🙂.")
        self.assertEqual(ef.convert("yay :D!!"), "yay 😃!!")

    def test_longer_forms_are_recognised(self):
        self.assertEqual(ef.convert("ok :-)))"), "ok 😃")
        self.assertEqual(ef.convert("ok :))"), "ok 😃")
        self.assertEqual(ef.convert("sad :(("), "sad ☹️")
        self.assertEqual(ef.convert("=) =D"), "🙂 😃")

    def test_ordinary_text_is_not_turned_into_a_smiley(self):
        # These all changed before: a list item, an option, a time, a drive, an acronym.
        for text in ("see step 8) then", "option B) is good", "meet at 3: ok", "the DX station", "on D: drive",
                     "an X3 phone", "(see 8)", "a)", "1) one 2) two"):
            with self.subTest(text=text):
                self.assertEqual(ef.convert(text), text)

    def test_a_smiley_inside_a_word_or_address_is_left_alone(self):
        for text in ("a:)b", "x:D", "what:D", "C:/Program", "http://x.com:8080/a:D", "12:30:45",
                     "https://example.com/a:)", "www.example.com/:D", "price: 5:P", "(:)", "&:)"):
            with self.subTest(text=text):
                self.assertEqual(ef.convert(text), text)

    def test_a_code_span_is_left_alone(self):
        self.assertEqual(ef.convert("use `:)` or :)"), "use `:)` or 🙂")
        self.assertEqual(ef.convert("`:smile:` :smile:"), "`:smile:` 😄")

    def test_a_smiley_in_bold_still_counts(self):
        self.assertEqual(ef.convert("\x02:)\x02"), "\x02🙂\x02")

    def test_a_smiley_next_to_an_address_still_changes(self):
        self.assertEqual(ef.convert(":) see https://example.com/:D"), "🙂 see https://example.com/:D")

    def test_the_text_can_be_switched_to_aliases_only(self):
        self.assertEqual(ef.convert(":) :smile:", smileys=False), ":) 😄")

    def test_nothing_is_changed_when_both_are_off_or_empty(self):
        self.assertEqual(ef.convert(":) :smile:", smileys=False, aliases=False), ":) :smile:")
        self.assertEqual(ef.convert(""), "")

    def test_every_smiley_key_is_a_word_of_its_own(self):
        for key, value in ef.SMILEYS.items():
            self.assertEqual(ef.convert(f"a {key} b"), f"a {value} b", key)

    def test_converting_twice_changes_nothing_more(self):
        once = ef.convert("hi :) <3 :smile: xD")
        self.assertEqual(ef.convert(once), once)


class Aliases(unittest.TestCase):
    def test_aliases_and_english_names_become_emoji(self):
        self.assertEqual(ef.convert(":thumbsup::heart:"), "👍❤️")
        self.assertEqual(ef.convert("so :grinning_face:"), "so 😀")

    def test_an_unknown_name_is_left_as_typed(self):
        self.assertEqual(ef.convert(":not_an_alias: 12:30:45"), ":not_an_alias: 12:30:45")

    def test_a_failure_returns_the_text_and_never_raises(self):
        with mock.patch.object(ef.emoji, "emojize", side_effect=RuntimeError("boom")):
            self.assertEqual(ef.convert("a :) :smile:"), "a :) :smile:")


class Suggestions(unittest.TestCase):
    def test_names_that_start_with_the_text_come_first(self):
        names = [name for name, _ in ef.suggest("smi")]
        self.assertTrue(names)
        self.assertTrue(names[0].startswith("smi"))
        starts = [n.startswith("smi") for n in names]
        self.assertEqual(starts, sorted(starts, reverse=True))

    def test_each_suggestion_is_the_emoji_for_its_name(self):
        for name, char in ef.suggest("heart", limit=20):
            self.assertEqual(ef.convert(f":{name}:"), char, name)

    def test_the_list_is_capped_and_needs_two_letters(self):
        self.assertLessEqual(len(ef.suggest("sm", limit=5)), 5)
        self.assertEqual(ef.suggest("s"), [])
        self.assertEqual(ef.suggest(""), [])

    def test_skin_tones_are_hidden_unless_asked_for(self):
        self.assertFalse(any("skin_tone" in n for n, _ in ef.suggest("thumbs", limit=50)))
        self.assertTrue(any("skin_tone" in n for n, _ in ef.suggest("thumbs_up_light_skin", limit=50)))

    def test_a_word_inside_a_name_matches_after_the_prefix_ones(self):
        names = [n for n, _ in ef.suggest("cat", limit=50)]
        self.assertIn("cat", names)


class Settings(unittest.TestCase):
    def client(self, **kw):
        c = RudeChatClient.__new__(RudeChatClient)
        c.use_emojis, c.emoji_smileys, c.emoji_outgoing, c.emoji_incoming = True, True, True, False
        for key, value in kw.items():
            setattr(c, key, value)
        return c

    def test_what_you_send_is_converted_and_what_others_send_is_not_by_default(self):
        c = self.client()
        self.assertEqual(c.replace_emojis("hi :) :smile:"), "hi 🙂 😄")
        self.assertEqual(c.replace_incoming_emojis("hi :) :smile:"), "hi :) :smile:")

    def test_incoming_can_be_turned_on(self):
        c = self.client(emoji_incoming=True)
        self.assertEqual(c.replace_incoming_emojis("hi :) :smile:"), "hi 🙂 😄")

    def test_outgoing_can_be_turned_off(self):
        c = self.client(emoji_outgoing=False)
        self.assertEqual(c.replace_emojis("hi :) :smile:"), "hi :) :smile:")

    def test_the_master_switch_turns_everything_off_including_aliases(self):
        c = self.client(use_emojis=False, emoji_incoming=True)
        self.assertEqual(c.replace_emojis("hi :) :smile:"), "hi :) :smile:")
        self.assertEqual(c.replace_incoming_emojis("hi :) :smile:"), "hi :) :smile:")

    def test_the_result_is_always_text(self):
        c = self.client(use_emojis=False)
        self.assertIsInstance(c.replace_emojis("x"), str)
        with mock.patch.object(ef.emoji, "emojize", side_effect=RuntimeError("boom")):
            self.assertEqual(self.client().replace_emojis("x :)"), "x :)")

    def test_smileys_alone_can_be_turned_off(self):
        c = self.client(emoji_smileys=False)
        self.assertEqual(c.replace_emojis("hi :) :smile:"), "hi :) 😄")

    def test_the_new_options_have_defaults_in_the_reloadable_table_and_the_template(self):
        rows = {row[0]: row for row in RudeChatClient._RELOADABLE_SETTINGS}
        self.assertEqual((rows["emoji_smileys"][3], rows["emoji_outgoing"][3], rows["emoji_incoming"][3]),
                         (True, True, False))
        from rudechat4.Util.server_defaults import default_server_options
        defaults = default_server_options()
        self.assertEqual((defaults["emoji_smileys"], defaults["emoji_outgoing"], defaults["emoji_incoming"]),
                         ("True", "True", "False"))

    def test_the_server_editor_lists_them_under_display(self):
        from rudechat4.GUI.rude_config_server import RudeConfigServer
        display = dict(RudeConfigServer.GROUPS)["Display"]
        for option in ("emoji_smileys", "emoji_outgoing", "emoji_incoming"):
            self.assertIn(option, display)
            self.assertEqual(RudeConfigServer.DEPENDENCIES[option], "use_emojis")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Autocomplete(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def entry(self, text=""):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        entry.hasFocus = lambda: True     # An offscreen window never has the focus
        entry.setText(text)
        entry.setFocus()
        return entry

    def key(self, key):
        return QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)

    def test_typing_a_colon_name_opens_the_list(self):
        entry = self.entry("hello :smi")
        self.assertTrue(entry.emoji_popup_active())
        self.assertGreater(entry._suggest.count(), 0)

    def test_nothing_opens_for_other_text(self):
        for text in ("hello", "hello :", "hello :s", "a:smi", "12:30", "http://x", "re: :)"):
            with self.subTest(text=text):
                entry = self.entry(text)
                self.assertFalse(entry.emoji_popup_active())

    def test_it_closes_when_the_name_is_gone(self):
        entry = self.entry("hello :smi")
        entry.setText("hello")
        self.assertFalse(entry.emoji_popup_active())

    def test_tab_puts_in_the_first_suggestion(self):
        entry = self.entry("hello :smile")
        first = entry._suggest.current_emoji()
        entry.keyPressEvent(self.key(Qt.Key.Key_Tab))
        self.assertEqual(entry.text(), "hello " + first)
        self.assertFalse(entry.emoji_popup_active())
        self.assertEqual(entry.cursorPosition(), len("hello " + first))

    def test_the_arrow_keys_choose_and_enter_then_accepts(self):
        entry = self.entry(":smile")
        names = [entry._suggest.item(i).data(Qt.ItemDataRole.UserRole) for i in range(entry._suggest.count())]
        entry.keyPressEvent(self.key(Qt.Key.Key_Down))
        entry.keyPressEvent(self.key(Qt.Key.Key_Return))
        self.assertEqual(entry.text(), names[1])

    def test_a_plain_enter_still_sends(self):
        entry = self.entry(":smile")
        sent = []
        entry.returnPressed.connect(lambda: sent.append(1))
        entry.keyPressEvent(self.key(Qt.Key.Key_Return))
        self.assertEqual(sent, [1])
        self.assertEqual(entry.text(), ":smile")

    def test_escape_closes_the_list_and_keeps_the_text(self):
        entry = self.entry(":smile")
        entry.keyPressEvent(self.key(Qt.Key.Key_Escape))
        self.assertFalse(entry.emoji_popup_active())
        self.assertEqual(entry.text(), ":smile")

    def test_a_click_takes_that_suggestion(self):
        entry = self.entry("x :smile")
        item = entry._suggest.item(2)
        entry._suggest.chosen = item.data(Qt.ItemDataRole.UserRole)
        entry._suggest.itemClicked.emit(item)
        self.assertEqual(entry.text(), "x " + item.data(Qt.ItemDataRole.UserRole))

    def test_it_can_be_turned_off(self):
        entry = self.entry("")
        entry.set_emoji_suggestions(False)
        entry.setText(":smile")
        self.assertFalse(entry.emoji_popup_active())

    def test_the_acceptance_is_one_undo_step(self):
        entry = self.entry(":smile")
        entry.accept_emoji()
        entry.undo()
        self.assertEqual(entry.text(), ":smile")

    def test_the_tab_and_arrow_filters_leave_the_keys_to_the_list(self):
        entry = self.entry(":smile")
        tab = TabEventFilter(entry, None, lambda: None, lambda: ":")
        arrows = ArrowKeyEventFilter(entry, lambda: self.fail("history"), lambda: self.fail("history"))
        self.assertFalse(tab.eventFilter(entry, self.key(Qt.Key.Key_Tab)))
        self.assertFalse(arrows.eventFilter(entry, self.key(Qt.Key.Key_Up)))
        self.assertFalse(arrows.eventFilter(entry, self.key(Qt.Key.Key_Down)))

    def test_the_filters_work_as_before_when_no_list_is_open(self):
        entry = self.entry("hello")
        went = []
        arrows = ArrowKeyEventFilter(entry, lambda: went.append("up"), lambda: went.append("down"))
        self.assertTrue(arrows.eventFilter(entry, self.key(Qt.Key.Key_Up)))
        self.assertEqual(went, ["up"])

    def test_the_gui_option_exists(self):
        path = os.path.join(os.path.dirname(ef.__file__), "..", "DefaultConfig", "gui_config.ini")
        with open(path, encoding="utf-8") as handle:
            self.assertIn("emoji_autocomplete = true", handle.read())


if __name__ == "__main__":
    unittest.main()
