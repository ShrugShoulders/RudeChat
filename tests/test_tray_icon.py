"""The tray icon has an image at every size a Linux tray host may ask for."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtGui import QGuiApplication, QIcon
    from rudechat4.GUI import gui_tray
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class TrayIcon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_the_icon_is_drawn_at_every_tray_size_when_the_theme_has_none(self):
        original = QIcon.fromTheme
        QIcon.fromTheme = staticmethod(lambda name, fallback=QIcon(): fallback)   # No installed icon, as in a source run
        self.addCleanup(setattr, QIcon, "fromTheme", original)
        icon = gui_tray.tray_icon_image()
        self.assertFalse(icon.isNull())
        self.assertEqual({size.width() for size in icon.availableSizes()}, set(gui_tray.TRAY_SIZES))
        for size in gui_tray.TRAY_SIZES:
            self.assertEqual(icon.pixmap(size, size).width(), size)

    def test_the_installed_theme_icon_is_used_by_name_when_there_is(self):
        installed = QIcon(os.path.join(gui_tray.G_SOURCE_DIR, "Resources", "Icons", "rude_icon_round_tray.png"))
        asked = []
        original = QIcon.fromTheme
        QIcon.fromTheme = staticmethod(lambda name, fallback=QIcon(): asked.append(name) or installed)
        self.addCleanup(setattr, QIcon, "fromTheme", original)
        self.assertIs(gui_tray.tray_icon_image().isNull(), False)
        self.assertEqual(asked, ["rudechat"])


if __name__ == "__main__":
    unittest.main()
