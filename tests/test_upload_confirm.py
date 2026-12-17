import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from rudechat4.Util.upload_check import looks_secret, upload_question, human_size


class Question(unittest.TestCase):
    def test_anything_in_the_config_folder_is_flagged(self):
        import os
        from rudechat4.global_variables import G_CONFIG_DIR
        for name in ("settings.json", "settings.json.bak", os.path.join("old_config", "gui_config.ini")):
            self.assertIn("passwords or keys", upload_question(os.path.join(G_CONFIG_DIR, name), "https://bpa.st/a"), name)

    def test_names_the_file_size_and_host(self):
        with tempfile.NamedTemporaryFile(suffix=".txt") as f:
            f.write(b"x" * 2048)
            f.flush()
            text = upload_question(f.name, "https://bpa.st/api/v1/paste")
        self.assertIn(os.path.basename(f.name), text)
        self.assertIn("2.0 KB", text)
        self.assertIn("bpa.st", text)
        self.assertIn("public", text)
        self.assertIn("1 day", text)

    def test_warns_about_secret_names_only(self):
        self.assertIn("passwords or keys", upload_question("/x/Libera.rudeserver", "https://bpa.st/a"))
        self.assertNotIn("passwords or keys", upload_question("/x/notes.txt", "https://bpa.st/a"))

    def test_secret_names(self):
        for name in ("id_rsa", ".env", ".env.local", "a.PEM", "x.rudeserver", "ID_ED25519"):
            self.assertTrue(looks_secret("/home/u/" + name), name)
        for name in ("notes.txt", "environment.py", "keyboard.txt"):
            self.assertFalse(looks_secret("/home/u/" + name), name)

    def test_missing_file_still_asks(self):
        self.assertIn("unknown size", upload_question("/no/such/file.txt", "https://bpa.st/a"))

    def test_sizes(self):
        self.assertEqual(human_size(5), "5 bytes")
        self.assertEqual(human_size(3 * 1024 * 1024), "3.0 MB")


class AskedBeforeUploading(unittest.TestCase):
    """start_upload must not start the upload unless the user says Yes."""

    def run_start(self, answer):
        from PyQt6.QtWidgets import QApplication, QMessageBox
        from rudechat4 import rude_gui
        from rudechat4.GUI import gui_entry
        QApplication.instance() or QApplication([])
        started = []

        class Loop:
            def create_task(self, coro, name=None):
                started.append(name)
                coro.close()

        class Client:
            loop = Loop()
            def sendable_channel(self, dcc_chat=False):
                return "#here"

            async def handle_upload(self, filename, channel):
                pass

        class Gui:
            irc_client = Client()
            confirm_upload = rude_gui.RudeGui.confirm_upload

        gui = Gui()
        with patch.object(gui_entry.QFileDialog, "getOpenFileName", return_value=("/tmp/a.txt", "")), \
             patch.object(gui_entry.QMessageBox, "exec", return_value=answer), \
             patch.object(gui_entry.QMessageBox, "__init__", lambda self, *a, **k: None), \
             patch.object(gui_entry.QMessageBox, "setDefaultButton", lambda self, b: None):
            rude_gui.RudeGui.start_upload(gui)
        return started

    def test_yes_uploads(self):
        from PyQt6.QtWidgets import QMessageBox
        self.assertEqual(self.run_start(QMessageBox.StandardButton.Yes), ["handle_upload"])

    def test_no_does_not_upload(self):
        from PyQt6.QtWidgets import QMessageBox
        self.assertEqual(self.run_start(QMessageBox.StandardButton.No), [])


if __name__ == "__main__":
    unittest.main()
