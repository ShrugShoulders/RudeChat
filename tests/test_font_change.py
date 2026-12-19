"""A font change takes effect at once: in new lines, in the text already shown, and in pop-out windows."""
import os
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
    from PyQt6.QtWidgets import QApplication, QTextEdit
    from rudechat4 import rude_gui
    from rudechat4.GUI import rude_popout
    from rudechat4.Util.rude_formatter import RudeFormatter, restyle_font
except ImportError:  # GUI dependencies are missing
    rude_gui = None


def fragments(edit):
    """Every run in the document as (text, family, point size, bold, foreground, anchor)."""
    found = []
    block = edit.document().begin()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            if fragment.isValid():
                fmt = fragment.charFormat()
                found.append((fragment.text(), fmt.fontFamilies()[0] if fmt.fontFamilies() else fmt.font().family(),
                              fmt.fontPointSize(), fmt.fontWeight() >= QFont.Weight.Bold.value,
                              fmt.foreground().color().name(), fmt.isAnchor()))
            iterator += 1
        block = block.next()
    return found


@unittest.skipIf(rude_gui is None, "GUI dependencies are missing")
class RestyleFont(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def chat(self):
        style = types.SimpleNamespace(chat_font_family="Courier", chat_font_size=12, window_bg="#000000",
                                      window_fg="#ffffff", url_color="#0000ff")
        edit = QTextEdit()
        formatter = RudeFormatter(style)
        cursor = edit.textCursor()
        for line in ("[12:00:00] <bob> hello \x02bold\x02 \x0304red\x03 http://example.com/x\n",
                     "[12:00:01] <alice> second line\n"):
            for text, fmt in formatter.decode_message(line):
                cursor.insertText(text, fmt)
        return edit, style, formatter

    def test_text_already_shown_gets_the_new_font(self):
        edit, _, _ = self.chat()
        before = fragments(edit)
        self.assertTrue(all(f[1] == "Courier" and f[2] == 12 for f in before))
        restyle_font(edit, "DejaVu Sans Mono", 17)
        after = fragments(edit)
        self.assertEqual(len(after), len(before))
        self.assertTrue(all(f[1] == "DejaVu Sans Mono" and f[2] == 17 for f in after), after)

    def test_colours_bold_links_and_text_are_kept(self):
        edit, _, _ = self.chat()
        before = fragments(edit)
        text = edit.toPlainText()
        restyle_font(edit, "DejaVu Sans Mono", 17)
        after = fragments(edit)
        self.assertEqual(edit.toPlainText(), text)
        self.assertEqual([(f[0], f[3], f[4], f[5]) for f in after], [(f[0], f[3], f[4], f[5]) for f in before])
        self.assertTrue(any(f[3] for f in after))   # something is bold
        self.assertTrue(any(f[5] for f in after))   # something is a link

    def test_a_line_that_arrives_after_the_change_matches_the_old_ones(self):
        edit, style, formatter = self.chat()
        restyle_font(edit, "DejaVu Sans Mono", 17)
        style.chat_font_family, style.chat_font_size = "DejaVu Sans Mono", 17
        cursor = edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        for text, fmt in formatter.decode_message("[12:00:02] <bob> new\n"):
            cursor.insertText(text, fmt)
        self.assertTrue(all(f[1] == "DejaVu Sans Mono" and f[2] == 17 for f in fragments(edit)))

    def test_the_view_stays_at_the_bottom_when_it_was_there(self):
        edit, _, _ = self.chat()
        edit.resize(300, 80)
        edit.show()
        cursor = edit.textCursor()
        for number in range(200):
            cursor.insertText(f"line {number}\n")
        bar = edit.verticalScrollBar()
        bar.setValue(bar.maximum())
        restyle_font(edit, "Courier", 20)
        self.assertGreaterEqual(bar.value(), bar.maximum() - 2)

    def test_an_empty_view_is_fine(self):
        restyle_font(QTextEdit(), "Courier", 14)


@unittest.skipIf(rude_gui is None, "GUI dependencies are missing")
class AppliedWithTheSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_apply_settings_restyles_the_chat_and_the_pop_outs(self):
        called = []
        gui = types.SimpleNamespace(
            highlight_away_users=lambda: called.append("away"), set_gui_theme=lambda: called.append("theme"),
            load_nickname_colors=lambda: {}, reset_nick_colors=lambda: None, apply_spellcheck_settings=lambda: None, set_shortcuts=lambda: None,
            apply_format_shortcuts=lambda: None, apply_format_settings=lambda: None, repaint_for_theme=lambda: None, apply_layout=lambda: None)
        gui.apply_font_change = lambda: called.append("font")
        rude_gui.RudeGui.apply_settings(gui)
        self.assertEqual(called[:3], ["away", "theme", "font"])  # The font follows the theme.

    def test_apply_font_change_reaches_the_chat_box_and_every_pop_out(self):
        chat = QTextEdit()
        chat.setPlainText("hello")
        seen = []
        popouts = {("S", "#a"): [object(), types.SimpleNamespace(apply_font_change=lambda: seen.append("a"))],
                   ("S", "#b"): [object(), types.SimpleNamespace(apply_font_change=lambda: seen.append("b"))]}
        gui = types.SimpleNamespace(chat_box=chat, chat_font_family="DejaVu Sans Mono", chat_font_size=15,
                                    chat_font_style="", pop_out_windows=popouts)
        rude_gui.RudeGui.apply_font_change(gui)
        self.assertEqual(sorted(seen), ["a", "b"])
        self.assertTrue(all(f[2] == 15 for f in fragments(chat)))

    def test_one_failing_pop_out_does_not_stop_the_rest(self):
        def fail():
            raise RuntimeError("closed")
        seen = []
        popouts = {("S", "#a"): [object(), types.SimpleNamespace(apply_font_change=fail)],
                   ("S", "#b"): [object(), types.SimpleNamespace(apply_font_change=lambda: seen.append("b"))]}
        gui = types.SimpleNamespace(chat_box=QTextEdit(), chat_font_family="Courier", chat_font_size=12,
                                    chat_font_style="", pop_out_windows=popouts)
        rude_gui.RudeGui.apply_font_change(gui)  # Does not raise.
        self.assertEqual(seen, ["b"])

    def test_a_pop_out_reapplies_its_theme_and_restyles_its_text(self):
        edit = QTextEdit()
        edit.setPlainText("hi there")
        themed = []
        popout = types.SimpleNamespace(form="FORM", display_text=edit, set_theme=lambda form: themed.append(form),
                                       parentGui=types.SimpleNamespace(chat_font_family="DejaVu Sans Mono", chat_font_size=19))
        rude_popout.RudePopout.apply_font_change(popout)
        self.assertEqual(themed, ["FORM"])
        self.assertTrue(all(f[2] == 19 for f in fragments(edit)))


if __name__ == "__main__":
    unittest.main()
