"""The theme preview on the Appearance tab."""
import re
import unittest

try:
    from PyQt6.QtWidgets import QApplication
    from rudechat4.GUI.theme_preview import ThemePreview
    from rudechat4.Util import themes
except ImportError:  # GUI dependencies are missing
    QApplication = None


@unittest.skipIf(QApplication is None, "PyQt6 is not available")
class Preview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_a_theme_reaches_every_part(self):
        preview = ThemePreview()
        preview.show_values(themes.THEMES["Dracula"])
        for widget in (preview.chat, preview.channels, preview.users, preview.topic, preview.entry):
            self.assertRegex(widget.styleSheet(), "#(282a36|343746|21222c)")
        self.assertEqual(preview.channels.item(1).background().color().name(), "#44475a")
        self.assertEqual(preview.users.item(2).foreground().color().name(), "#6272a4")

    def test_a_value_that_is_not_one_keeps_the_last_good_one(self):
        preview = ThemePreview()
        preview.show_values({("Chat", "chat_bg"): "#123456", ("Chat", "chat_font_size"): "14"})
        preview.show_values({("Chat", "chat_bg"): "#12; } * {", ("Chat", "chat_font_size"): "1x"})
        self.assertIn("background-color: #123456;", preview.chat.styleSheet())
        self.assertIn("font-size: 14px;", preview.chat.styleSheet())

    def test_a_huge_font_is_held_to_a_size_that_fits(self):
        preview = ThemePreview()
        preview.show_values({("Chat", "chat_font_size"): "400"})
        self.assertIn("font-size: 24px;", preview.chat.styleSheet())

    def test_the_sample_selection_comes_back_when_qt_drops_it(self):
        preview = ThemePreview()
        preview.entry.deselect()
        self.app.processEvents()
        self.assertEqual(preview.entry.selectedText(), "Type a message")

    def test_selected_input_text_can_be_read_in_every_built_in_theme(self):
        for name, theme in themes.THEMES.items():
            preview = ThemePreview()
            preview.show_values(theme)
            style = preview.entry.styleSheet()
            colour = re.search(r"[ ;]selection-color: (#\w+);", style)[1]
            self.assertGreaterEqual(themes.contrast(colour, theme["Entry", "entry_selected_bg"]), 4.5, name)


if __name__ == "__main__":
    unittest.main()
