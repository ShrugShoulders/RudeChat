"""The DCC and settings windows draw with the colours in gui_config.ini, whatever those are."""
import os
import tempfile
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton, QLineEdit, QCheckBox, QComboBox, QLabel
    from PyQt6.QtGui import QColor
    from rudechat4.GUI import window_theme as wt
    from rudechat4.GUI.dcc_window import DccWindow
    from rudechat4.rude_gui import RudeGui
    from test_dcc_window import Host
    from rudechat4.Client.rude_dcc import DccManager
    from rudechat4.Util.dcc import DccSettings
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e

LIGHT = dict(window_bg="#f5f5f0", window_fg="#202020", entry_bg="#ffffff", entry_fg="#101010", list_bg="#fafafa",
             list_channel_fg="#303030", list_channel_current_bg="#ffd27f", scrollbar_bg="#d0d0d0", url_color="#0044cc",
             window_font_family="Hack", window_font_size=12)
DARK = dict(window_bg="#101820", window_fg="#e0f0e0", entry_bg="#203040", entry_fg="#ffeecc", list_bg="#080c10",
            list_channel_fg="#aaddff", list_channel_current_bg="#7a1f1f", scrollbar_bg="#304050", url_color="#77aaff",
            window_font_family="Hack", window_font_size=12)

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Util import config_store
from settings_helper import save, temporary_settings


def pixel(widget, x=3, y=3):
    return widget.grab().toImage().pixelColor(x, y).name()


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Theme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def gui(self, colors):
        return types.SimpleNamespace(**colors)

    def form(self, gui):
        window = QWidget()
        layout = QVBoxLayout(window)
        for widget in (QLabel("label"), QLineEdit("text"), QCheckBox("box"), QComboBox(), QPushButton("button")):
            layout.addWidget(widget)
        wt.apply_window_theme(window, gui)
        window.resize(300, 260)
        window.show()
        self.app.processEvents()
        self.addCleanup(window.close)
        return window, layout

    def test_the_window_and_its_controls_use_the_configured_colours(self):
        for colors in (LIGHT, DARK):
            with self.subTest(bg=colors["window_bg"]):
                window, layout = self.form(self.gui(colors))
                self.assertEqual(pixel(window), colors["window_bg"])
                field, button = layout.itemAt(1).widget(), layout.itemAt(4).widget()
                self.assertEqual(pixel(field, field.width() // 2, field.height() // 2), colors["entry_bg"])
                self.assertEqual(pixel(button, button.width() // 2, 3), colors["entry_bg"])

    def test_the_palette_matches_for_controls_a_style_sheet_does_not_reach(self):
        palette = wt.window_palette(self.gui(DARK))
        role = palette.ColorRole
        self.assertEqual(palette.color(role.Window).name(), DARK["window_bg"])
        self.assertEqual(palette.color(role.WindowText).name(), DARK["window_fg"])
        self.assertEqual(palette.color(role.Base).name(), DARK["list_bg"])
        self.assertEqual(palette.color(role.Highlight).name(), DARK["list_channel_current_bg"])
        self.assertEqual(palette.color(role.Link).name(), DARK["url_color"])

    def test_selected_text_is_readable_on_light_and_dark_selections(self):
        self.assertEqual(wt.readable_on("#ffd27f"), "#000000")
        self.assertEqual(wt.readable_on("#7a1f1f"), "#ffffff")

    def test_the_style_sheet_names_every_configured_colour_and_the_font(self):
        sheet = wt.window_stylesheet(self.gui(DARK))
        for name in ("window_bg", "window_fg", "entry_bg", "entry_fg", "list_bg", "list_channel_fg", "list_channel_current_bg", "scrollbar_bg"):
            self.assertIn(DARK[name], sheet)
        self.assertIn("Hack", sheet)
        self.assertIn("12px", sheet)

    def test_an_unchecked_box_has_an_outline_that_shows_on_the_window(self):
        # Some styles (Ubuntu's) draw an unchecked box in nearly the window colour, so the sheet draws it.
        for colors in (DARK, LIGHT):
            sheet = wt.window_stylesheet(self.gui(colors))
            self.assertIn("QCheckBox::indicator", sheet)
            self.assertIn("QRadioButton::indicator", sheet)
            window = QWidget()
            layout = QVBoxLayout(window)
            box = QCheckBox("box")
            layout.addWidget(box)
            wt.apply_window_theme(window, self.gui(colors))
            window.show()
            self.app.processEvents()
            self.addCleanup(window.close)
            image = box.grab().toImage()
            # The indicator is at the left edge. Its outline must differ from the window behind it.
            outline = {image.pixelColor(x, image.height() // 2).name() for x in range(0, 6)}
            self.assertGreater(len(outline), 1, f"the box can't be seen on {colors['window_bg']}")

    def test_the_tick_image_exists_and_reads_on_the_selection_colour(self):
        for selection, expected in (("#ffd27f", "check_dark.png"), ("#7a1f1f", "check_light.png")):
            path = wt.check_mark(selection)
            self.assertTrue(path.endswith(expected))
            self.assertTrue(os.path.isfile(path), path)
            self.assertNotIn("\\", path)
            self.assertTrue(os.path.isfile(path.replace(".png", "@2x.png")))

    def test_a_missing_or_bad_colour_falls_back_to_the_default(self):
        values = wt.theme_values(types.SimpleNamespace(window_bg="not a colour", window_fg=None))
        self.assertEqual(values["window_bg"], wt.DEFAULTS["window_bg"])
        self.assertEqual(values["window_fg"], wt.DEFAULTS["window_fg"])
        self.assertTrue(QColor(wt.window_stylesheet(types.SimpleNamespace()).split("color:")[1].split(";")[0].strip()).isValid())

    def test_applying_twice_does_not_restyle_and_a_change_does(self):
        widget = QWidget()
        self.assertTrue(wt.apply_window_theme(widget, self.gui(DARK)))
        self.assertFalse(wt.apply_window_theme(widget, self.gui(DARK)))
        self.assertTrue(wt.apply_window_theme(widget, self.gui(LIGHT)))

    def test_a_font_name_cannot_add_style_rules(self):
        sheet = wt.window_stylesheet(self.gui({**DARK, "window_font_family": "x; } QWidget { color: red"}))
        self.assertNotIn("color: red", sheet)

    def test_a_deleted_window_is_ignored(self):
        from PyQt6 import sip
        widget = QWidget()
        sip.delete(widget)
        self.assertFalse(wt.apply_window_theme(widget, self.gui(DARK)))

    def test_the_file_is_read_for_a_window_shown_before_the_main_window(self):
        with tempfile.TemporaryDirectory() as folder:
            temporary_settings(self, folder)
            save(config_store.APP, "[Chat]\nwindow_bg = #123456\nwindow_fg = oops\nwindow_font_size = 99999\n[Entry]\nentry_bg = #654321\n")
            theme = wt.theme_from_settings()
        self.assertEqual(theme.window_bg, "#123456")
        self.assertEqual(theme.window_fg, wt.DEFAULTS["window_fg"])        # Bad colour
        self.assertEqual(theme.window_font_size, wt.DEFAULTS["window_font_size"])   # Out of range
        self.assertEqual(theme.entry_bg, "#654321")
        self.assertEqual(theme.list_bg, wt.DEFAULTS["list_bg"])            # Missing
        temporary_settings(self)
        self.assertEqual(wt.theme_from_settings().window_bg, wt.DEFAULTS["window_bg"])


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class SettingsWindowTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_settings_form_uses_the_configured_colours(self):
        import shutil
        from pathlib import Path
        from rudechat4.GUI.rude_config_gui import RudeConfigGui
        template = Path(wt.__file__).resolve().parent.parent / "DefaultConfig" / "gui_config.ini"
        for colors in (LIGHT, DARK):
            with self.subTest(bg=colors["window_bg"]), tempfile.TemporaryDirectory() as folder:
                temporary_settings(self, folder)
                save(config_store.APP, template.read_text(encoding="utf-8"))
                window = QWidget()
                layout = QVBoxLayout(window)
                form = RudeConfigGui(window, config_store.APP, lambda: None)
                layout.addWidget(form)
                wt.apply_window_theme(window, types.SimpleNamespace(**colors))
                window.show()
                self.app.processEvents()
                self.addCleanup(window.close)
                self.assertEqual(pixel(window, 2, 2), colors["window_bg"])
                self.assertEqual(pixel(form.widget, 2, 2), colors["window_bg"])
                field = form.widget.findChildren(QLineEdit)[0]
                self.assertEqual(pixel(field, field.width() - 5, field.height() // 2), colors["entry_bg"])  # Clear of the text


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class DccWindowTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, colors):
        manager = DccManager(Host(), DccSettings(download_folder="/nonexistent/dcc"))
        client = types.SimpleNamespace(server_name="Example", dcc=manager, shown=[], loop=None)
        gui = types.SimpleNamespace(clients={"Example": client}, irc_client=client, dcc_window=None,
                                    THEMED_WINDOWS=RudeGui.THEMED_WINDOWS, **colors)
        window = DccWindow(gui)
        gui.dcc_window = window
        window.resize(940, 360)
        window.show()
        self.app.processEvents()
        self.addCleanup(window.close)
        return window, gui

    def test_the_dcc_window_uses_the_configured_colours(self):
        for colors in (LIGHT, DARK):
            with self.subTest(bg=colors["window_bg"]):
                window, _ = self.make(colors)
                self.assertEqual(pixel(window), colors["window_bg"])
                table = window.table.viewport()
                self.assertEqual(pixel(table, 5, table.height() - 5), colors["list_bg"])
                for button in (window.accept_button, window.folder_button):
                    self.assertEqual(pixel(button, button.width() // 2, 3), colors["entry_bg"])

    def test_a_changed_theme_reaches_the_open_window(self):
        window, gui = self.make(DARK)
        for name, value in LIGHT.items():
            setattr(gui, name, value)
        RudeGui.apply_window_themes(gui)
        self.app.processEvents()
        self.assertEqual(pixel(window), LIGHT["window_bg"])

    def test_windows_that_were_never_opened_are_skipped(self):
        gui = types.SimpleNamespace(THEMED_WINDOWS=RudeGui.THEMED_WINDOWS, dcc_window=None, **DARK)
        RudeGui.apply_window_themes(gui)   # No error

    def test_every_kept_window_is_in_the_list(self):
        self.assertEqual(set(RudeGui.THEMED_WINDOWS), {"dcc_window", "settings_window", "user_info_window"})


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class SmallWindowsTheme(unittest.TestCase):
    """The windows that have no parent to inherit from: they must not draw in the system's colours."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def saved_theme(self):
        temporary_settings(self)
        save(config_store.APP, "[Chat]\nwindow_bg = #123456\nwindow_fg = #fedcba\n[Entry]\nentry_bg = #654321\n")

    def shown(self, window):
        window.show()
        self.app.processEvents()
        self.addCleanup(window.close)
        return window

    def test_the_nickname_editor_uses_the_saved_theme(self):
        from rudechat4.GUI.nick_editor import NickEditor
        self.saved_theme()
        editor = self.shown(NickEditor(lambda key, value: None))
        self.assertEqual(pixel(editor), "#123456")
        self.assertEqual(pixel(editor.color_input, 6, 2), "#654321")   # Above the glyphs: text and placeholder are anti-aliased in other colours

    def test_the_channel_list_editor_uses_the_saved_theme(self):
        from rudechat4.GUI.channel_expand import ChannelExp
        self.saved_theme()
        editor = self.shown(ChannelExp("#a,#b", lambda value: None))
        self.assertEqual(pixel(editor), "#123456")
        self.assertEqual(pixel(editor.channel_input, 6, 2), "#654321")   # Above the glyphs: text and placeholder are anti-aliased in other colours

    def test_the_user_info_window_uses_the_main_windows_theme(self):
        from rudechat4.GUI.gui_windows import WindowsMixin
        client = types.SimpleNamespace(user_details=lambda user: None)
        gui = types.SimpleNamespace(irc_client=client, log_on=False, **DARK)
        WindowsMixin.open_user_info(gui, "bob")
        self.addCleanup(gui.user_info_window.close)
        self.app.processEvents()
        self.assertEqual(pixel(gui.user_info_window), DARK["window_bg"])

    def test_a_changed_theme_reaches_an_open_user_info_window(self):
        from rudechat4.GUI.gui_windows import WindowsMixin
        client = types.SimpleNamespace(user_details=lambda user: None)
        gui = types.SimpleNamespace(irc_client=client, log_on=False, THEMED_WINDOWS=RudeGui.THEMED_WINDOWS, **DARK)
        WindowsMixin.open_user_info(gui, "bob")
        self.addCleanup(gui.user_info_window.close)
        for name, value in LIGHT.items():
            setattr(gui, name, value)
        RudeGui.apply_window_themes(gui)
        self.app.processEvents()
        self.assertEqual(pixel(gui.user_info_window), LIGHT["window_bg"])


if __name__ == "__main__":
    unittest.main()
