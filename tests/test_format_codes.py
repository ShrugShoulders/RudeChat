"""Colour and format helpers, the *bold* shorthand, the live preview, the buttons and the colour picker."""
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from rudechat4.Util import format_codes as fc

try:
    from PyQt6.QtGui import QFont, QTextCursor
    from PyQt6.QtWidgets import QApplication, QWidget
    from rudechat4.Components.rude_message_entry import RudeMessageEntry
    from rudechat4.Components.rude_format_bar import RudeFormatBar
    from rudechat4.Components.rude_color_picker import RudeColorPicker
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


class Helpers(unittest.TestCase):
    def test_colour_prefixes(self):
        self.assertEqual(fc.color_prefix(4), "\x0304")
        self.assertEqual(fc.color_prefix("4", "12"), "\x0304,12")
        self.assertEqual(fc.color_prefix(None, 5), "\x0399,05")
        self.assertEqual(fc.color_prefix(), "\x03")

    def test_colour_numbers_are_checked(self):
        self.assertEqual(fc.color_number("7"), "07")
        self.assertIsNone(fc.color_number("100"))
        self.assertIsNone(fc.color_number("red"))
        self.assertIsNone(fc.color_number(-1))

    def test_a_digit_after_the_selection_is_not_read_as_a_colour(self):
        text, end = fc.wrap_with_color("ab5", 0, 2, 4)
        self.assertEqual(text, "\x0304ab\x03\x02\x025")
        self.assertEqual(fc.strip_codes(text), "ab5")
        kinds = [(t, s["fg"]) for a, b, code, s in fc.scan(text) if not code for t in [text[a:b]]]
        self.assertEqual(kinds, [("ab", 4), ("5", None)])

    def test_a_selection_starting_with_comma_digit_is_not_read_as_a_background(self):
        text, _ = fc.wrap_with_color(",5 apples", 0, 9, 4)
        runs = [(text[a:b], s["fg"], s["bg"]) for a, b, code, s in fc.scan(text) if not code]
        self.assertEqual(runs, [(",5 apples", 4, None)])

    def test_scan_follows_the_chat_decoder(self):
        text = "\x02bold\x02 \x0304,12red\x03 \x1Ditalic\x0F plain"
        runs = [(text[a:b], dict((k, v) for k, v in s.items() if v)) for a, b, code, s in fc.scan(text) if not code]
        self.assertEqual(runs[0], ("bold", {"bold": True}))
        self.assertEqual(runs[2], ("red", {"fg": 4, "bg": 12}))
        self.assertEqual(runs[4], ("italic", {"italic": True}))
        self.assertEqual(runs[-1], (" plain", {}))

    def test_scan_codes_cover_every_code_character(self):
        text = "\x0304,12ab\x02c"
        covered = "".join(text[a:b] for a, b, code, s in fc.scan(text) if code)
        self.assertEqual(covered, "\x0304,12\x02")

    def test_color_99_is_the_default_and_a_bare_code_resets(self):
        runs = [(s["fg"], s["bg"]) for a, b, code, s in fc.scan("\x0304,12a\x0399b\x03c") if not code]
        self.assertEqual(runs, [(4, 12), (None, 12), (None, None)])

    def test_inverse_swaps_and_a_second_one_swaps_back(self):
        runs = [(s["fg"], s["bg"], s["inverse"]) for a, b, code, s in fc.scan("\x0304,12a\x16b\x16c") if not code]
        self.assertEqual(runs, [(4, 12, False), (12, 4, True), (4, 12, False)])

    def test_strip_codes_keeps_the_text(self):
        self.assertEqual(fc.strip_codes("\x02a\x0304,12b\x03\x1Dc\x0F, 5"), "ab" "c, 5")
        self.assertFalse(fc.has_codes("plain"))
        self.assertTrue(fc.has_codes("\x02x"))


class Shorthand(unittest.TestCase):
    def conv(self, text):
        return fc.shorthand_to_codes(text)

    def test_the_four_marks(self):
        self.assertEqual(self.conv("a *b* c"), "a \x02b\x02 c")
        self.assertEqual(self.conv("a _b_ c"), "a \x1Db\x1D c")
        self.assertEqual(self.conv("a __b__ c"), "a \x1Fb\x1F c")
        self.assertEqual(self.conv("a ~~b~~ c"), "a \x1Eb\x1E c")

    def test_marks_at_the_ends_and_beside_punctuation(self):
        self.assertEqual(self.conv("*hi*"), "\x02hi\x02")
        self.assertEqual(self.conv("(*hi*)!"), "(\x02hi\x02)!")
        self.assertEqual(self.conv("*a b c*."), "\x02a b c\x02.")

    def test_two_kinds_together(self):
        self.assertEqual(self.conv("*a* and _b_"), "\x02a\x02 and \x1Db\x1D")

    def test_ordinary_text_is_left_alone(self):
        for text in ("snake_case_name", "2*3*4", "see *.txt and *.log", "a * b * c", "a _ b _ c", "file_a_b",
                     "http://x.example/a_b_c", "50% * 2", "~5 min", "**", "__", "* *", "_ _"):
            with self.subTest(text=text):
                self.assertEqual(self.conv(text), text)

    def test_a_backslash_keeps_a_mark_as_typed(self):
        self.assertEqual(self.conv(r"\*not bold\*"), "*not bold*")
        self.assertEqual(self.conv(r"\_x\_"), "_x_")

    def test_commands_are_not_changed_except_the_text_of_me(self):
        self.assertEqual(self.conv("/nick *a*"), "/nick *a*")
        self.assertEqual(self.conv("/join #*x*"), "/join #*x*")
        self.assertEqual(self.conv("/me is *happy*"), "/me is \x02happy\x02")
        self.assertEqual(self.conv("/ME is *happy*"), "/ME is \x02happy\x02")

    def test_the_result_reads_back_as_formatting(self):
        text = self.conv("hello *big* _world_")
        runs = [(text[a:b], s["bold"], s["italic"]) for a, b, code, s in fc.scan(text) if not code]
        self.assertEqual(runs, [("hello ", False, False), ("big", True, False), (" ", False, False), ("world", False, True)])


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Entry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def entry(self, text="", select=None):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        entry.setText(text)
        if select:
            cursor = entry.textCursor()
            cursor.setPosition(select[0])
            cursor.setPosition(select[1], QTextCursor.MoveMode.KeepAnchor)
            entry.setTextCursor(cursor)
        return entry

    def test_a_format_with_nothing_selected_goes_at_the_cursor(self):
        entry = self.entry("ab")
        entry.setCursorPosition(1)
        entry.apply_irc_format("\x02")
        self.assertEqual(entry.text(), "a\x02b")
        self.assertEqual(entry.cursorPosition(), 2)

    def test_a_colour_with_nothing_selected_goes_at_the_cursor(self):
        entry = self.entry("ab")
        entry.setCursorPosition(2)
        entry.apply_irc_color("04")
        self.assertEqual(entry.text(), "ab\x0304")

    def test_a_background_colour_on_a_selection(self):
        entry = self.entry("hello world", (0, 5))
        entry.apply_irc_color(12, background=True)
        self.assertEqual(entry.text(), "\x0399,12hello\x03 world")

    def test_a_bad_colour_changes_nothing(self):
        entry = self.entry("hello", (0, 5))
        entry.apply_irc_color("zz")
        self.assertEqual(entry.text(), "hello")

    def test_the_last_colour_can_be_used_again(self):
        entry = self.entry("one two", (0, 3))
        entry.apply_irc_color("04")
        entry.setText("one two")
        cursor = entry.textCursor()
        cursor.setPosition(4)
        cursor.setPosition(7, QTextCursor.MoveMode.KeepAnchor)
        entry.setTextCursor(cursor)
        entry.apply_last_color()
        self.assertEqual(entry.text(), "one \x0304two\x03")

    def test_the_repeat_does_nothing_before_any_colour_was_used(self):
        entry = self.entry("one", (0, 3))
        entry.apply_last_color()
        self.assertEqual(entry.text(), "one")

    def test_clear_formatting_on_the_selection_and_on_the_line(self):
        entry = self.entry("\x02a\x02 \x0304b\x03 c", (0, 3))
        entry.clear_formatting()
        self.assertEqual(entry.text(), "a \x0304b\x03 c")
        entry.moveCursor(QTextCursor.MoveOperation.End)
        entry.clear_formatting()
        self.assertEqual(entry.text(), "a b c")

    def test_a_change_can_be_undone_in_one_step(self):
        entry = self.entry("hello", (0, 5))
        entry.apply_irc_format("\x02")
        entry.undo()
        self.assertEqual(entry.text(), "hello")

    def test_the_picker_shortcut_and_the_picker_apply_a_colour(self):
        entry = self.entry("hello", (0, 5))
        entry.show_color_picker()
        picker = entry._picker
        self.assertTrue(picker.isVisible())
        picker.background_mode.setChecked(True)
        picker.buttons[4].click()
        self.assertEqual(entry.text(), "\x0399,04hello\x03")
        self.assertFalse(picker.isVisible())

    def test_the_new_shortcuts_exist(self):
        entry = self.entry()
        keys = {s.key().toString() for s in entry.findChildren(type(entry._format_shortcuts[0]))}
        self.assertIn("Ctrl+K", keys)
        self.assertIn("Ctrl+Shift+K", keys)


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Preview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def formats(self, entry, text):
        entry.setText(text)
        layout = entry.document().firstBlock().layout()
        return [(r.start, r.length, r.format) for r in layout.formats()]

    def test_text_takes_the_look_of_its_codes(self):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        formats = self.formats(entry, "\x02hi\x02 \x0304red\x03")
        by_start = {start: fmt for start, length, fmt in formats}
        self.assertEqual(by_start[1].fontWeight(), QFont.Weight.Bold)
        self.assertEqual(by_start[8].foreground().color().name(), "#aa0000")

    def test_the_codes_themselves_are_dimmed(self):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        formats = self.formats(entry, "\x0304ab")
        first = min(formats, key=lambda f: f[0])
        self.assertEqual((first[0], first[1]), (0, 3))
        self.assertEqual(first[2].foreground().color().name(), "#7f7f7f")

    def test_inverse_uses_the_entry_colours(self):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        entry.set_preview_colors("#112233", "#445566")
        formats = self.formats(entry, "\x16x")
        text = [f for f in formats if f[0] == 1][0][2]
        self.assertEqual(text.foreground().color().name(), "#445566")
        self.assertEqual(text.background().color().name(), "#112233")

    def test_an_emoji_does_not_shift_the_styling(self):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        formats = self.formats(entry, "\U0001F600\x02b\x02")
        bold = [f for f in formats if f[2].fontWeight() == QFont.Weight.Bold][0]
        self.assertEqual((bold[0], bold[1]), (3, 1))

    def test_it_can_be_turned_off_and_on_and_never_changes_the_text(self):
        entry = RudeMessageEntry(spell_enabled=False)
        self.addCleanup(entry.deleteLater)
        entry.set_preview_enabled(False)
        self.assertEqual(self.formats(entry, "\x02hi"), [])
        entry.set_preview_enabled(True)
        self.app.processEvents()   # Qt re-highlights after the event loop turns
        self.assertTrue(self.formats(entry, "\x02hi"))
        self.assertEqual(entry.text(), "\x02hi")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Buttons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.parent = QWidget()
        self.entry = RudeMessageEntry(self.parent, spell_enabled=False)
        self.bar = RudeFormatBar(self.entry, self.parent)
        self.addCleanup(self.parent.deleteLater)

    def select_all(self, text):
        self.entry.setText(text)
        self.entry.selectAll()

    def test_the_bar_is_attached_to_its_entry(self):
        self.assertIs(self.entry.format_bar, self.bar)

    def test_no_button_takes_focus_from_the_entry(self):
        from PyQt6.QtCore import Qt
        for button in self.bar.buttons.values():
            self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_each_format_button_wraps_the_selection(self):
        for key, code in (("bold", "\x02"), ("italic", "\x1D"), ("underline", "\x1F"), ("strike", "\x1E"),
                          ("inverse", "\x16")):
            with self.subTest(key=key):
                self.select_all("hello")
                self.bar.buttons[key].click()
                self.assertEqual(self.entry.text(), f"{code}hello\x0F")

    def test_clear_removes_the_codes(self):
        self.entry.setText("\x02hi\x02")
        self.bar.buttons["clear"].click()
        self.assertEqual(self.entry.text(), "hi")

    def test_the_colour_button_opens_the_picker(self):
        self.bar.buttons["color"].click()
        self.assertTrue(self.entry._picker.isVisible())
        self.entry._picker.hide()

    def test_the_repeat_button_uses_the_last_colour(self):
        self.select_all("one")
        self.entry.apply_irc_color(4)
        self.select_all("two")
        self.bar.buttons["last"].click()
        self.assertEqual(self.entry.text(), "\x0304two\x03")

    def test_the_bar_can_be_hidden(self):
        self.parent.show()
        self.bar.setVisible(False)
        self.assertFalse(self.bar.isVisible())
        self.parent.hide()


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Picker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_it_has_every_colour_and_the_default(self):
        picker = RudeColorPicker()
        self.addCleanup(picker.deleteLater)
        self.assertEqual(sorted(picker.buttons), list(range(0, 99)) + [99])
        self.assertIn("Red (04)", picker.buttons[4].toolTip())
        self.assertEqual(picker.buttons[40].toolTip(), "Colour 40")  # The names for 16 and up do not match the colours.

    def test_a_pick_is_emitted_with_the_mode_and_remembered_without_repeats(self):
        picker = RudeColorPicker()
        self.addCleanup(picker.deleteLater)
        got = []
        picker.picked.connect(lambda n, b: got.append((n, b)))
        picker.buttons[4].click()
        picker.background_mode.setChecked(True)
        picker.buttons[12].click()
        picker.buttons[4].click()
        picker.text_mode.setChecked(True)
        picker.buttons[4].click()
        self.assertEqual(got, [(4, False), (12, True), (4, True), (4, False)])
        self.assertEqual(picker.recent[0], (4, False))
        self.assertEqual(len(picker.recent), len(set(picker.recent)))

    def test_it_opens_below_when_there_is_room(self):
        from PyQt6.QtCore import QPoint, QRect, QSize
        from rudechat4.Components.rude_color_picker import place_popup
        screen = QRect(0, 0, 1000, 800)
        self.assertEqual(place_popup(QRect(100, 100, 80, 24), QSize(300, 200), screen), QPoint(100, 124))

    def test_it_opens_above_when_the_window_is_near_the_bottom(self):
        from PyQt6.QtCore import QPoint, QRect, QSize
        from rudechat4.Components.rude_color_picker import place_popup
        screen = QRect(0, 0, 1000, 800)
        anchor = QRect(100, 760, 80, 24)   # Its bottom edge is at 783, the popup needs 200
        self.assertEqual(place_popup(anchor, QSize(300, 200), screen), QPoint(100, 560))

    def test_it_stays_inside_the_screen_on_the_right_and_when_neither_side_fits(self):
        from PyQt6.QtCore import QPoint, QRect, QSize
        from rudechat4.Components.rude_color_picker import place_popup
        screen = QRect(0, 25, 1000, 300)    # A short screen with a menu bar
        point = place_popup(QRect(900, 150, 80, 24), QSize(300, 280), screen)
        self.assertEqual(point.x(), 700)
        self.assertEqual(point.y(), 45)
        self.assertGreaterEqual(point.y(), screen.top())
        self.assertLessEqual(point.y() + 280, screen.bottom() + 1)

    def test_the_popup_is_fully_on_the_screen_after_it_opens(self):
        from PyQt6.QtCore import QRect
        from PyQt6.QtGui import QGuiApplication
        picker = RudeColorPicker()
        self.addCleanup(picker.deleteLater)
        available = QGuiApplication.primaryScreen().availableGeometry()
        picker.open_at(QRect(available.left() + 50, available.bottom() - 20, 80, 20))
        self.assertTrue(available.contains(picker.geometry()), (available, picker.geometry()))
        self.assertLess(picker.geometry().top(), available.bottom() - 20 - 100)   # Well above the anchor, not below it
        picker.hide()

    def test_recent_colours_are_capped(self):
        picker = RudeColorPicker()
        self.addCleanup(picker.deleteLater)
        for number in range(20):
            picker.remember(number, False)
        self.assertEqual(len(picker.recent), 8)
        self.assertEqual(picker.recent[0], (19, False))


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Settings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_options_reach_the_main_entry_and_every_pop_out(self):
        from rudechat4 import rude_gui
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        entries = []
        for _ in range(2):
            entry = RudeMessageEntry(parent, spell_enabled=False)
            RudeFormatBar(entry, parent)
            entries.append(entry)
        main, popped = entries
        gui = types.SimpleNamespace(
            text_field=main, pop_out_windows={"a": (None, types.SimpleNamespace(input=popped))},
            format_preview_enabled=False, format_bar_enabled=False, emoji_autocomplete_enabled=False, entry_fg="#112233", entry_bg="#445566",
            master=types.SimpleNamespace())
        parent.show()
        rude_gui.RudeGui.apply_format_settings(gui)
        for entry in entries:
            self.assertFalse(entry.format_bar.isVisible())
            self.assertIsNone(entry.preview.document())
            self.assertEqual(entry.preview.foreground, "#112233")
        gui.format_preview_enabled = gui.format_bar_enabled = True
        rude_gui.RudeGui.apply_format_settings(gui)
        for entry in entries:
            self.assertTrue(entry.format_bar.isVisible())
            self.assertIs(entry.preview.document(), entry.document())
        parent.hide()

    def test_the_shipped_defaults_and_the_editor_know_the_options(self):
        from rudechat4.GUI.rude_config_gui import RudeConfigGui
        path = os.path.join(os.path.dirname(fc.__file__), "..", "DefaultConfig", "gui_config.ini")
        text = open(path, encoding="utf-8").read()
        for line in ("format_bar = false", "format_preview = true", "format_shorthand = false"):
            self.assertIn(line, text)
        for option in ("format_bar", "format_preview", "format_shorthand"):
            self.assertIn(option, RudeConfigGui.NEW_GUI_OPTIONS["Entry"])


class IniEdit(unittest.TestCase):
    def test_an_existing_value_is_replaced_and_the_rest_is_untouched(self):
        from rudechat4.Util.config_values import set_ini_value
        text = "[Chat]\nformat_bar = true\n\n[Entry]\n# note\nspellcheck = true\nFormat_Bar=true\nother = 1\n"
        out = set_ini_value(text, "Entry", "format_bar", "false")
        self.assertEqual(out, "[Chat]\nformat_bar = true\n\n[Entry]\n# note\nspellcheck = true\nformat_bar = false\nother = 1\n")

    def test_a_missing_option_or_section_is_added(self):
        from rudechat4.Util.config_values import set_ini_value
        self.assertEqual(set_ini_value("[Entry]\na = 1\n", "Entry", "format_bar", "false"), "[Entry]\nformat_bar = false\na = 1\n")
        self.assertEqual(set_ini_value("[Chat]\na = 1\n", "Entry", "format_bar", "false"), "[Chat]\na = 1\n\n[Entry]\nformat_bar = false\n")
        self.assertEqual(set_ini_value("", "Entry", "format_bar", "true"), "\n[Entry]\nformat_bar = true\n")

    def test_line_endings_and_other_sections_are_kept(self):
        from rudechat4.Util.config_values import set_ini_value
        out = set_ini_value("[Entry]\r\nformat_bar = true\r\n[Lists]\r\nformat_bar = x\r\n", "Entry", "format_bar", "false")
        self.assertEqual(out, "[Entry]\r\nformat_bar = false\r\n[Lists]\r\nformat_bar = x\r\n")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class ToggleBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def gui(self, folder):
        from PyQt6.QtGui import QAction
        from rudechat4 import rude_gui
        from rudechat4.GUI import gui_settings
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        entry = RudeMessageEntry(parent, spell_enabled=False)
        RudeFormatBar(entry, parent)
        action = QAction("Show Formatting Buttons", parent)
        action.setCheckable(True)
        action.setChecked(True)
        gui = types.SimpleNamespace(
            text_field=entry, pop_out_windows={}, format_preview_enabled=True, format_bar_enabled=True, emoji_autocomplete_enabled=True,
            entry_fg="#fff", entry_bg="#000", master=types.SimpleNamespace(colors_format_bar_action=action))
        gui.apply_format_settings = lambda: rude_gui.RudeGui.apply_format_settings(gui)
        gui.set_format_bar = lambda v: rude_gui.RudeGui.set_format_bar(gui, v)
        action.toggled.connect(gui.set_format_bar)
        parent.show()
        self.addCleanup(parent.hide)
        patch = mock.patch.object(gui_settings, "G_CONFIG_DIR", folder)
        patch.start()
        self.addCleanup(patch.stop)
        return gui, entry, action, rude_gui

    def test_the_shortcut_hides_and_shows_the_bar_keeps_the_menu_in_step_and_saves(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "gui_config.ini")
            with open(path, "w") as handle:
                handle.write("[Entry]\n# keep me\nformat_bar = true\nspellcheck = true\n")
            gui, entry, action, rude_gui = self.gui(folder)
            rude_gui.RudeGui.toggle_format_bar(gui)
            self.assertFalse(entry.format_bar.isVisible())
            self.assertFalse(action.isChecked())
            self.assertEqual(open(path).read(), "[Entry]\n# keep me\nformat_bar = false\nspellcheck = true\n")
            with open(path, "rb") as handle:  # On Windows a second newline translation would leave "\r\r\n".
                self.assertNotIn(b"\r\r", handle.read())
            rude_gui.RudeGui.toggle_format_bar(gui)
            self.assertTrue(entry.format_bar.isVisible())
            self.assertTrue(action.isChecked())
            self.assertIn("format_bar = true", open(path).read())

    def test_the_menu_item_does_the_same(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            gui, entry, action, rude_gui = self.gui(folder)
            action.setChecked(False)
            self.assertFalse(entry.format_bar.isVisible())
            self.assertFalse(gui.format_bar_enabled)
            self.assertIn("format_bar = false", open(os.path.join(folder, "gui_config.ini")).read())

    def test_a_file_that_cannot_be_written_still_changes_the_bar(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            gui, entry, action, rude_gui = self.gui(os.path.join(folder, "no", "such"))
            action.setChecked(False)
            self.assertFalse(entry.format_bar.isVisible())

    def test_the_bar_is_off_when_the_file_does_not_say(self):
        import tempfile
        from rudechat4 import rude_gui
        from rudechat4.GUI import gui_settings
        with tempfile.TemporaryDirectory() as folder:
            open(os.path.join(folder, "gui_config.ini"), "w").write("[Chat]\nwindow_bg = #000000\n")
            gui = types.SimpleNamespace()
            with mock.patch.object(gui_settings, "G_CONFIG_DIR", folder):
                rude_gui.RudeGui.read_config(gui)
        self.assertFalse(gui.format_bar_enabled)
        self.assertTrue(gui.format_preview_enabled)

    def test_the_shortcut_is_a_window_shortcut_with_a_default(self):
        from rudechat4.Util import shortcuts
        self.assertEqual(shortcuts.DEFAULTS["toggle_format_bar"], "Ctrl+Shift+F")
        self.assertIn("toggle_format_bar", shortcuts.LABELS)
        self.assertTrue(any("formatting buttons" in line for line in shortcuts.help_lines()))


if __name__ == "__main__":
    unittest.main()
