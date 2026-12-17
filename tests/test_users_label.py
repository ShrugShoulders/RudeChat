"""The users label keeps the theme's background and font through an update."""
import os
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QLabel, QListWidget
    from rudechat4.GUI.gui_users import UserListMixin
except ImportError:  # GUI dependencies are missing
    UserListMixin = None


@unittest.skipIf(UserListMixin is None, "PyQt6 is not available")
class UsersLabel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_away_and_back_change_only_the_text_colour(self):
        gui = type("Gui", (UserListMixin,), {})()
        gui.window_fg, gui.window_bg = "#eeeeee", "#101010"
        gui.window_font_family, gui.window_font_size = "Hack", 13
        gui.user_selector_label, gui.user_selector_list = QLabel(), QListWidget()
        for away, colour in ((True, "red"), (False, "#eeeeee")):
            gui.irc_client = types.SimpleNamespace(is_away=away, channel_users={}, current_channel="#a")
            gui.update_users_label()
            style = gui.user_selector_label.styleSheet()
            for part in (f"color: {colour};", "background-color: #101010;", "Hack", "font-size: 13px;"):
                self.assertIn(part, style)


if __name__ == "__main__":
    unittest.main()
