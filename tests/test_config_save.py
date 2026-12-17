"""Check that the config window's Save writes a whole file or nothing, and keeps secrets private.
Needs PyQt6, no display.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QWidget
    from rudechat4.GUI import rude_config_gui
    from rudechat4.GUI.rude_config_gui import RudeConfigGui
    from rudechat4.GUI.rude_config_server import RudeConfigServer
    from rudechat4.Util import atomic_write
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e

DEFAULTS = Path(__file__).resolve().parent.parent / "src" / "rudechat4" / "DefaultConfig"


POSIX_MODES = unittest.skipIf(sys.platform == "win32", "file modes are not used on Windows")

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Util import config_store
from settings_helper import save, temporary_settings


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class SaveConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from rudechat4.Util.fonts import load_bundled_fonts
        load_bundled_fonts()  # The default font is the bundled one, which the editor checks for

    def setUp(self):
        self.folder = temporary_settings(self)
        self.saved = []
        self.parent = QWidget()
        self.warnings = []
        patcher = mock.patch.object(rude_config_gui.QMessageBox, "warning", lambda *a, **k: self.warnings.append(a[2]))
        patcher.start()
        self.addCleanup(patcher.stop)

    def editor(self, name):
        """The editor for the app settings or for a server, filled from the shipped template."""
        template = "gui_config.ini" if name == config_store.APP else "libera.rudeserver"
        save(name, (DEFAULTS / template).read_text(encoding="utf-8"))
        window = RudeConfigGui if name == config_store.APP else RudeConfigServer
        return window(self.parent, name, lambda: self.saved.append(True))

    def leftovers(self):
        return [f for f in os.listdir(self.folder) if f.endswith(".tmp")]

    def contents(self):
        return Path(config_store.settings_path()).read_bytes()

    def test_the_config_windows_can_be_resized(self):
        for name in (config_store.APP, "libera"):
            with self.subTest(name=name):
                parent = QWidget()
                self.addCleanup(parent.deleteLater)
                save(name, (DEFAULTS / ("gui_config.ini" if name == config_store.APP else "libera.rudeserver")).read_text(encoding="utf-8"))
                window = RudeConfigGui if name == config_store.APP else RudeConfigServer
                window(parent, name, lambda: None)
                self.assertEqual((parent.width(), parent.height()), RudeConfigGui.DEFAULT_SIZE)
                parent.resize(900, 800)
                self.assertEqual((parent.width(), parent.height()), (900, 800))
                parent.resize(10, 10)   # Not smaller than the minimum
                self.assertEqual((parent.width(), parent.height()), RudeConfigGui.MINIMUM_SIZE)
                self.assertNotEqual(parent.minimumSize(), parent.maximumSize())

    @POSIX_MODES
    def test_the_settings_file_is_private(self):
        editor = self.editor("libera")
        os.chmod(config_store.settings_path(), 0o644)
        editor.save_config()
        self.assertEqual(self.saved, [True])
        self.assertEqual(mode(config_store.settings_path()), 0o600)
        self.assertEqual(self.leftovers(), [])

    @POSIX_MODES
    def test_the_file_is_never_readable_by_others_even_with_a_loose_umask(self):
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        editor = self.editor("libera")
        os.unlink(config_store.settings_path())
        editor.save_config()
        self.assertEqual(mode(config_store.settings_path()), 0o600)

    def test_a_proportional_or_missing_font_is_refused_and_nothing_is_saved(self):
        editor = self.editor(config_store.APP)
        before = self.contents()
        for family in ("No Such Font Anywhere", ""):
            with self.subTest(family=family):
                picker = editor.entries[("Chat", "chat_font_family")]
                picker.addItem(family)  # The picker offers no such font. This is the check behind it.
                picker.setCurrentIndex(picker.count() - 1)
                editor.save_config()
                self.assertEqual(self.contents(), before)
                self.assertEqual(self.saved, [])
        self.assertEqual(len(self.warnings), 2)
        self.assertIn("monospace", self.warnings[0])

    def test_the_bundled_font_is_accepted(self):
        editor = self.editor(config_store.APP)
        editor.entries[("Chat", "chat_font_family")].setCurrentText("Hack")
        editor.save_config()
        self.assertEqual(self.saved, [True])
        self.assertEqual(self.warnings, [])

    def test_a_failed_write_leaves_the_old_file_whole_and_says_so(self):
        editor = self.editor("libera")
        before = self.contents()
        editor.entries[("IRC", "nickname")].setText("Ruder")
        with mock.patch.object(atomic_write.os, "fsync", side_effect=OSError(28, "No space left on device")):
            editor.save_config()
        self.assertEqual(self.contents(), before)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.saved, [])
        self.assertIn("No space left on device", self.warnings[0])

    def test_a_failure_while_swapping_leaves_the_old_file_whole(self):
        editor = self.editor(config_store.APP)
        before = self.contents()
        with mock.patch.object(atomic_write.os, "replace", side_effect=OSError(13, "Permission denied")):
            editor.save_config()
        self.assertEqual(self.contents(), before)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.saved, [])

    def test_a_new_server_name_makes_a_new_server_and_keeps_the_old(self):
        editor = self.editor("libera")
        before = config_store.server_stamp("libera")
        editor.rename_choice = lambda old, new: "copy"  # Stands in for the dialog
        editor.entries[("IRC", "server_name")].setText("Other")
        editor.save_config()
        self.assertEqual(config_store.server_names(), ["libera", "other"])
        self.assertEqual(config_store.server_stamp("libera"), before)
        self.assertEqual(editor.config_file, "other")

    def test_a_non_ascii_value_is_written_as_utf8(self):
        editor = self.editor(config_store.APP)
        editor.entries[("Entry", "spellcheck_language")].setText("café")
        editor.save_config()
        self.assertIn("café".encode("utf-8"), self.contents())
        self.assertEqual(config_store.read_app_settings().get("Entry", "spellcheck_language"), "café")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Helper(unittest.TestCase):
    @POSIX_MODES
    def test_a_private_file_is_private_from_the_start(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "secret.ini")
            seen = []
            real = os.replace
            with mock.patch.object(atomic_write.os, "replace",
                                   lambda src, dst: (seen.append(mode(src)), real(src, dst))):
                atomic_write.write_text_atomically_sync(path, "x", private=True)
            self.assertEqual(seen, [0o600])
            self.assertEqual(mode(path), 0o600)

    def test_it_does_not_write_through_an_existing_temp_name(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.ini")
            Path(path).write_text("old")
            with mock.patch.object(atomic_write.uuid, "uuid4", return_value=mock.Mock(hex="fixed")):
                Path(path + ".fixed.tmp").write_text("planted")
                with self.assertRaises(FileExistsError):
                    atomic_write.write_text_atomically_sync(path, "new")
            self.assertEqual(Path(path).read_text(), "old")
            self.assertEqual(Path(path + ".fixed.tmp").read_text(), "planted")


if __name__ == "__main__":
    unittest.main()
