"""Pop-out windows draw with the same colours and fonts as the main window, and follow a changed theme."""
import os
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QWidget, QLabel, QPushButton
    from rudechat4.GUI import rude_popout
    from rudechat4.Components.rude_message_entry import RudeMessageEntry
    from rudechat4.Components.rude_text_browser import RudeTextBrowser
    from rudechat4.Components.rude_topic_label import RudeTopicLabel
    from rudechat4.Components.rude_user_list_widget import RudeUserListWidget
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e

THEME_A = dict(window_bg="#101820", window_fg="#e0f0e0", chat_bg="#0a0a1a", chat_fg="#ddeeff", entry_bg="#203040",
               entry_fg="#ffeecc", entry_selected_bg="#00ffee", list_bg="#080c10", list_user_fg="#aaddff",
               scrollbar_bg="#304050", url_color="#77aaff")
THEME_B = dict(window_bg="#f5f5f0", window_fg="#202020", chat_bg="#ffffff", chat_fg="#101010", entry_bg="#eeeeee",
               entry_fg="#000033", entry_selected_bg="#ffd27f", list_bg="#fafafa", list_user_fg="#303030",
               scrollbar_bg="#d0d0d0", url_color="#0044cc")
FONTS = dict(window_font_family="Hack", window_font_size=13, chat_font_family="Hack", chat_font_size=14,
             entry_font_family="Hack", entry_font_size=15, list_font_family="Hack", list_font_size=16,
             window_font_style="", chat_font_style="", entry_font_style="", list_font_style="")


def pixel(widget, x, y):
    return widget.grab().toImage().pixelColor(x, y).name()


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class PopoutTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, theme):
        """A pop-out's widgets in a window, themed by the real ``set_theme``."""
        gui = types.SimpleNamespace(**theme, **FONTS)
        form = QWidget()
        ui = types.SimpleNamespace(parentGui=gui, form=form)
        ui.topic_label = RudeTopicLabel(parent=form)
        ui.display_text = RudeTextBrowser(parent=form)
        ui.input = RudeMessageEntry(form)
        ui.user_label = QLabel("Users (0)", form)
        ui.user_list = RudeUserListWidget(parent=form, client=None, channel="#c")
        ui.pushButton = QPushButton("Pop In", form)
        ui.topic_label.setText("Topic: hello")
        ui.set_theme = lambda f: rude_popout.RudePopout.set_theme(ui, f)
        ui.apply_font_change = lambda: ui.set_theme(form)
        ui.set_theme(form)
        form.resize(500, 400)
        for i, widget in enumerate((ui.topic_label, ui.display_text, ui.input, ui.user_label, ui.user_list, ui.pushButton)):
            widget.setGeometry(10, 10 + i * 60, 300, 50)
        form.show()
        self.app.processEvents()
        self.addCleanup(form.close)
        return ui, gui

    def test_every_part_has_the_main_windows_colours(self):
        for theme in (THEME_A, THEME_B):
            with self.subTest(bg=theme["window_bg"]):
                ui, _ = self.make(theme)
                self.assertEqual(pixel(ui.form, 400, 380), theme["window_bg"])                # The window
                self.assertEqual(pixel(ui.topic_label, 290, 3), theme["window_bg"])           # Topic and user labels
                self.assertEqual(pixel(ui.user_label, 290, 3), theme["window_bg"])
                self.assertEqual(pixel(ui.display_text.viewport(), 5, 5), theme["chat_bg"])
                self.assertEqual(pixel(ui.input, 290, 3), theme["entry_bg"])                  # Was the system's colour before
                self.assertEqual(pixel(ui.user_list.viewport(), 5, 40), theme["list_bg"])
                self.assertEqual(pixel(ui.pushButton, 150, 3), theme["entry_bg"])

    def test_the_sheets_carry_the_text_colours_and_fonts(self):
        ui, gui = self.make(THEME_A)
        self.assertIn(THEME_A["window_fg"], ui.topic_label.styleSheet())
        self.assertIn(THEME_A["window_fg"], ui.user_label.styleSheet())
        self.assertIn(THEME_A["chat_fg"], ui.display_text.styleSheet())
        self.assertIn(THEME_A["entry_fg"], ui.input.styleSheet())
        self.assertIn(THEME_A["entry_selected_bg"], ui.input.styleSheet())
        self.assertIn("15px", ui.input.styleSheet())
        self.assertIn(THEME_A["list_user_fg"], ui.user_list.styleSheet())
        self.assertIn(THEME_A["window_fg"], ui.form.styleSheet())

    def test_the_input_colours_match_the_main_windows_entry(self):
        """The main window's entry sheet and the pop-out's are the same text, apart from white space."""
        from rudechat4 import rude_gui
        ui, gui = self.make(THEME_A)
        main = types.SimpleNamespace(**THEME_A, **FONTS)

        class Recorder:
            def __init__(self):
                self.sheets = []

            def setStyleSheet(self, text):
                self.sheets.append(text)

            def styleSheet(self):
                return self.sheets[-1] if self.sheets else ""

            def __getattr__(self, name):
                return lambda *a, **k: None

        for name in ("chat_box", "topic_label", "master", "text_field", "user_selector_list", "channel_selector_list",
                     "user_selector_label", "channel_selector_label", "id_label"):
            setattr(main, name, Recorder())
        main.setStyleSheet = lambda text: None
        main.list_channel_current_bg = "blue"
        main.list_channel_fg = "#fff"
        main.highlight_who_channels = lambda: None
        main.apply_window_themes = lambda: None
        rude_gui.RudeGui.set_gui_theme(main)
        norm = lambda text: " ".join(text.split())
        self.assertEqual(norm(main.text_field.sheets[-1]), norm(ui.input.styleSheet()))

    def test_the_link_colour_follows_the_theme(self):
        ui, _ = self.make(THEME_A)
        self.assertEqual(ui.topic_label.palette().color(ui.topic_label.palette().ColorRole.Link).name(), THEME_A["url_color"])

    def test_a_changed_theme_reaches_the_open_pop_out(self):
        ui, gui = self.make(THEME_A)
        for name, value in THEME_B.items():
            setattr(gui, name, value)
        ui.apply_font_change()
        self.app.processEvents()
        self.assertEqual(pixel(ui.form, 400, 380), THEME_B["window_bg"])
        self.assertEqual(pixel(ui.input, 290, 3), THEME_B["entry_bg"])
        self.assertEqual(pixel(ui.display_text.viewport(), 5, 5), THEME_B["chat_bg"])


if __name__ == "__main__":
    unittest.main()
