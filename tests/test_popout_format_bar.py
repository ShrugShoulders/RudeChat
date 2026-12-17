"""A pop-out has the formatting bar, and its own shortcut to show or hide it."""
import types
import unittest
from unittest import mock

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QWidget
    from rudechat4 import rude_gui
    from rudechat4.GUI.rude_popout import RudePopout
    IMPORT_ERROR = None
except ImportError as error:
    IMPORT_ERROR = error

CTRL_SHIFT = None if IMPORT_ERROR else Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class PopoutFormatBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def popout(self):
        gui = mock.MagicMock(log_on=False, spellcheck_enabled=False, spellcheck_language="en", url_color="#ffffff",
                             format_bar_enabled=False, format_preview_enabled=True, side_pane_place="right", show_topic=True, popout_width=0, emoji_autocomplete_enabled=False,
                             entry_fg="#ffffff", entry_bg="#000000", shortcut_keys={"toggle_format_bar": "Ctrl+Shift+F"})
        for area in ("window", "chat", "entry", "list"):
            setattr(gui, f"{area}_font_family", "Courier")
            setattr(gui, f"{area}_font_size", 12)

        def toggle():
            gui.format_bar_enabled = not gui.format_bar_enabled
            ui.format_bar.setVisible(gui.format_bar_enabled)

        gui.toggle_format_bar.side_effect = toggle
        window = QWidget()
        ui = RudePopout()
        ui.parentGui = gui
        ui.channel = "#a"
        ui.irc_client = mock.MagicMock()
        ui.setupUi(window)
        window.show()
        window.activateWindow()
        ui.input.setFocus()
        self.app.processEvents()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        return gui, ui

    def press(self, ui, key):
        QTest.keyClick(ui.input, key, CTRL_SHIFT)
        self.app.processEvents()

    def test_the_shortcut_typed_in_a_pop_out_shows_and_hides_the_bar(self):
        gui, ui = self.popout()
        self.assertFalse(ui.format_bar.isVisible())
        self.press(ui, Qt.Key.Key_F)
        self.assertTrue(ui.format_bar.isVisible())
        self.press(ui, Qt.Key.Key_F)
        self.assertFalse(ui.format_bar.isVisible())

    def test_a_click_in_the_chat_puts_the_cursor_in_the_entry_box(self):
        gui, ui = self.popout()
        ui.display_text.setFocus()
        QTest.mouseClick(ui.display_text.viewport(), Qt.MouseButton.LeftButton)
        self.assertTrue(ui.input.hasFocus())

    def test_a_pop_out_follows_the_side_pane_and_topic_settings(self):
        gui, ui = self.popout()
        for place, column in (("left", 0), ("right", 1), ("split", 1), ("hidden", 1)):
            with self.subTest(place=place):
                gui.side_pane_place, gui.show_topic = place, place != "hidden"
                ui.apply_layout()
                self.app.processEvents()
                self.assertEqual(ui.splitter.indexOf(ui.side_pane), column)
                self.assertEqual(ui.side_pane.isVisible(), place != "hidden")
                self.assertEqual(ui.topic_label.isVisible(), place != "hidden")

    def test_a_changed_shortcut_reaches_an_open_pop_out(self):
        gui, ui = self.popout()
        owner = types.SimpleNamespace(text_field=mock.MagicMock(), pop_out_windows={"a": (None, ui)},
                                      shortcut_keys={"toggle_format_bar": "Ctrl+Shift+Y"})
        rude_gui.RudeGui.apply_format_shortcuts(owner)
        self.press(ui, Qt.Key.Key_F)
        gui.toggle_format_bar.assert_not_called()
        self.press(ui, Qt.Key.Key_Y)
        gui.toggle_format_bar.assert_called_once()
