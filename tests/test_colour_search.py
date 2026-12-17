"""The nickname colour search shows only what matches, even when nothing does."""
import os
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QLineEdit, QPushButton, QTableWidget
    from rudechat4.GUI.rude_colours import RudeColours
except ImportError:  # GUI dependencies are missing
    RudeColours = None


@unittest.skipIf(RudeColours is None, "PyQt6 is not available")
class ColourSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_rows_follow_the_search(self):
        tab = types.SimpleNamespace(color_options={"alice": "#111111", "bob": "#222222"},
                                    nicks_list=QTableWidget(0, 2), search_bar=QLineEdit(),
                                    selectedIndex=-1, selectedKey=None, edit_button=QPushButton())
        tab.update_list = lambda filtered=None: RudeColours.update_list(tab, filtered)
        for query, rows in (("zzz", 0), ("ali", 1), ("", 2)):
            tab.search_bar.setText(query)
            RudeColours.filter_list(tab, None)
            self.assertEqual(tab.nicks_list.rowCount(), rows, query)


if __name__ == "__main__":
    unittest.main()
