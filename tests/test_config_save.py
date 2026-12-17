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
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.saved = []
        self.parent = QWidget()
        self.warnings = []
        patcher = mock.patch.object(rude_config_gui.QMessageBox, "warning", lambda *a, **k: self.warnings.append(a[2]))
        patcher.start()
        self.addCleanup(patcher.stop)

    def editor(self, name):
        path = os.path.join(self.folder.name, name)
        shutil.copy(DEFAULTS / name, path)
        window = RudeConfigServer if name.endswith(".rudeserver") else RudeConfigGui
        return window(self.parent, path, lambda: self.saved.append(True)), path

    def leftovers(self):
        return [f for f in os.listdir(self.folder.name) if f.endswith(".tmp")]

    def test_the_config_windows_can_be_resized(self):
        for name in ("gui_config.ini", "libera.rudeserver"):
            with self.subTest(name=name):
                parent = QWidget()
                self.addCleanup(parent.deleteLater)
                path = os.path.join(self.folder.name, name)
                shutil.copy(DEFAULTS / name, path)
                window = RudeConfigServer if name.endswith(".rudeserver") else RudeConfigGui
                window(parent, path, lambda: None)
                self.assertEqual((parent.width(), parent.height()), RudeConfigGui.DEFAULT_SIZE)
                parent.resize(900, 800)
                self.assertEqual((parent.width(), parent.height()), (900, 800))
                parent.resize(10, 10)   # Not smaller than the minimum
                self.assertEqual((parent.width(), parent.height()), RudeConfigGui.MINIMUM_SIZE)
                self.assertNotEqual(parent.minimumSize(), parent.maximumSize())

    @POSIX_MODES
    def test_a_server_file_is_saved_private(self):
        editor, path = self.editor("libera.rudeserver")
        os.chmod(path, 0o644)
        editor.save_config()
        self.assertEqual(self.saved, [True])
        self.assertEqual(mode(path), 0o600)
        self.assertEqual(self.leftovers(), [])
        self.assertIn("server_name", Path(path).read_text())

    @POSIX_MODES
    def test_the_file_is_never_readable_by_others_even_with_a_loose_umask(self):
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        editor, path = self.editor("libera.rudeserver")
        os.unlink(path)
        editor.config_file = path
        editor.save_config()
        self.assertEqual(mode(path), 0o600)

    @POSIX_MODES
    def test_a_file_without_secrets_keeps_its_permissions(self):
        editor, path = self.editor("gui_config.ini")
        os.chmod(path, 0o640)
        editor.save_config()
        self.assertEqual(self.saved, [True])
        self.assertEqual(mode(path), 0o640)
        self.assertEqual(self.leftovers(), [])

    def test_a_proportional_or_missing_font_is_refused_and_nothing_is_saved(self):
        editor, path = self.editor("gui_config.ini")
        before = Path(path).read_bytes()
        for family in ("No Such Font Anywhere", ""):
            with self.subTest(family=family):
                editor.entries[("Chat", "chat_font_family")].setText(family)
                editor.save_config()
                self.assertEqual(Path(path).read_bytes(), before)
                self.assertEqual(self.saved, [])
        self.assertEqual(len(self.warnings), 2)
        self.assertIn("monospace", self.warnings[0])

    def test_the_bundled_font_is_accepted(self):
        editor, path = self.editor("gui_config.ini")
        editor.entries[("Chat", "chat_font_family")].setText("hack")
        editor.save_config()
        self.assertEqual(self.saved, [True])
        self.assertEqual(self.warnings, [])

    def test_a_failed_write_leaves_the_old_file_whole_and_says_so(self):
        editor, path = self.editor("libera.rudeserver")
        before = Path(path).read_bytes()
        with mock.patch.object(atomic_write.os, "fsync", side_effect=OSError(28, "No space left on device")):
            editor.save_config()
        self.assertEqual(Path(path).read_bytes(), before)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.saved, [])
        self.assertIn("No space left on device", self.warnings[0])

    def test_a_failure_while_swapping_leaves_the_old_file_whole(self):
        editor, path = self.editor("gui_config.ini")
        before = Path(path).read_bytes()
        with mock.patch.object(atomic_write.os, "replace", side_effect=OSError(13, "Permission denied")):
            editor.save_config()
        self.assertEqual(Path(path).read_bytes(), before)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.saved, [])

    @POSIX_MODES
    def test_a_new_server_name_makes_a_new_private_file_and_keeps_the_old(self):
        editor, path = self.editor("libera.rudeserver")
        before = Path(path).read_bytes()
        editor.entries[("IRC", "server_name")].setText("Other")
        editor.save_config()
        new = os.path.join(self.folder.name, "other.rudeserver")
        self.assertTrue(os.path.exists(new))
        self.assertEqual(mode(new), 0o600)
        self.assertEqual(Path(path).read_bytes(), before)
        self.assertEqual(editor.config_file, new)

    def test_a_non_ascii_value_is_written_in_the_encoding_the_readers_use(self):
        editor, path = self.editor("gui_config.ini")
        editor.entries[("Entry", "spellcheck_language")].setText("café")
        editor.save_config()
        import configparser
        read = configparser.ConfigParser(interpolation=None)
        read.read(path)
        self.assertEqual(read.get("Entry", "spellcheck_language"), "café")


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
