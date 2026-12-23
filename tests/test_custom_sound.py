"""Choosing your own notification sound. No sound is played and no GUI window is shown.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from rudechat4.Util import config_store, sound
from settings_helper import save, temporary_settings
from test_capabilities import RudeChatClient


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def make(self, name):
        path = os.path.join(self.folder, name)
        open(path, "wb").close()
        return path

    def test_blank_and_missing_files_are_refused(self):
        self.assertIn("No sound file", sound.check_sound_file(""))
        self.assertIn("doesn't exist", sound.check_sound_file(os.path.join(self.folder, "no.wav")))

    def test_wav_is_accepted_everywhere(self):
        for platform in ("linux", "darwin", "win32"):
            with mock.patch.object(sound.sys, "platform", platform):
                self.assertIsNone(sound.check_sound_file(self.make("ping.wav")))

    def test_other_formats_depend_on_the_system(self):
        path = self.make("ping.mp3")
        with mock.patch.object(sound.sys, "platform", "darwin"):
            self.assertIsNone(sound.check_sound_file(path))
        with mock.patch.object(sound.sys, "platform", "win32"):
            self.assertIn("isn't a sound format", sound.check_sound_file(path))
        self.assertIn("isn't a sound format", sound.check_sound_file(self.make("notes.txt")))

    def test_mac_plays_with_afplay_and_a_path_with_spaces(self):
        path = self.make("my ping.wav")
        with mock.patch.object(sound.sys, "platform", "darwin"), \
                mock.patch.object(sound.shutil, "which", return_value="/usr/bin/afplay"), \
                mock.patch.object(sound.subprocess, "run") as run:
            self.assertIsNone(sound.play_sound_file(path))
        run.assert_called_once_with(["afplay", path], check=False)

    def test_linux_uses_the_first_player_installed(self):
        path = self.make("ping.ogg")
        with mock.patch.object(sound.sys, "platform", "linux"), \
                mock.patch.object(sound.shutil, "which", side_effect=lambda p: p if p == "pw-play" else None), \
                mock.patch.object(sound.subprocess, "run") as run:
            self.assertIsNone(sound.play_sound_file(path))
        self.assertEqual(run.call_args.args[0], ["pw-play", path])

    def test_linux_aplay_is_not_used_for_other_formats(self):
        path = self.make("ping.mp3")
        with mock.patch.object(sound.sys, "platform", "linux"), \
                mock.patch.object(sound.shutil, "which", side_effect=lambda p: p if p == "aplay" else None):
            self.assertIn("No sound player", sound.play_sound_file(path))

    def test_windows_plays_with_winsound(self):
        path = self.make("ping.wav")
        fake = SimpleNamespace(SND_FILENAME=2, PlaySound=mock.Mock())
        with mock.patch.object(sound.sys, "platform", "win32"), mock.patch.dict("sys.modules", {"winsound": fake}):
            self.assertIsNone(sound.play_sound_file(path))
        fake.PlaySound.assert_called_once_with(path, 2)


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Choice(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.chosen = os.path.join(folder.name, "mine.wav")
        open(self.chosen, "wb").close()

    def client(self, chosen):
        client = RudeChatClient.__new__(RudeChatClient)
        client.custom_sound_file = chosen
        return client

    def test_the_chosen_file_is_played(self):
        self.assertEqual(self.client(self.chosen).custom_sound_path(), self.chosen)

    def test_blank_or_unplayable_choice_plays_the_built_in_sound(self):
        for chosen in ("", "   ", self.chosen + ".gone"):
            path = self.client(chosen).custom_sound_path()
            self.assertTrue(path.endswith("Notification4.wav"), chosen)

    def test_custom_sounds_on_plays_the_file_on_every_system(self):
        for name in ("mac_trigger_sound", "linux_trigger_sound", "win_trigger_sound"):
            client = self.client(self.chosen)
            client.custom_sounds = True
            with mock.patch.object(sound, "play_sound_file", return_value=None) as play:
                getattr(client, name)()
            play.assert_called_once_with(self.chosen)

    def test_private_messages_use_their_own_file_and_fall_back_to_the_mention_file(self):
        other = self.chosen + ".other.wav"
        open(other, "wb").close()
        self.addCleanup(os.remove, other)
        client = self.client(self.chosen)
        client.private_sound_file = other
        self.assertEqual(client.custom_sound_path(private=True), other)
        self.assertEqual(client.custom_sound_path(private=False), self.chosen)
        client.private_sound_file = ""
        self.assertEqual(client.custom_sound_path(private=True), self.chosen)
        client.private_sound_file = other + ".gone"
        self.assertEqual(client.custom_sound_path(private=True), self.chosen)

    def test_a_private_ping_asks_for_the_private_sound(self):
        client = self.client(self.chosen)
        client.custom_sounds = True
        with mock.patch.object(sound, "play_sound_file", return_value=None), \
                mock.patch.object(type(client), "custom_sound_path", return_value=self.chosen) as path:
            client.linux_trigger_sound(True)
            client.linux_trigger_sound()
        self.assertEqual([call.args for call in path.call_args_list], [(True,), (False,)])

    def test_the_built_in_ping_on_linux_plays_the_bundled_file_with_no_shell(self):
        client = self.client(self.chosen)
        client.custom_sounds = False
        with mock.patch.object(sound, "play_sound_file", return_value=None) as play, \
                mock.patch("os.system") as shell:
            client.linux_trigger_sound()
        self.assertTrue(play.call_args.args[0].endswith("Notification4.wav"))
        shell.assert_not_called()

    def test_with_no_player_the_ping_falls_back_to_the_bell_and_does_not_raise(self):
        client = self.client(self.chosen)
        client.custom_sounds = False
        with mock.patch.object(sound, "play_sound_file", return_value="No sound player was found."), \
                mock.patch("builtins.open", side_effect=OSError), self.assertLogs(level="WARNING") as logged:
            client.linux_trigger_sound()
            client.linux_trigger_sound()
        self.assertEqual(len(logged.output), 1)  # Said once, not for every ping

    def test_the_setting_is_read_and_defaults_to_blank(self):
        temporary_settings(self)
        base = "[IRC]\nserver_name = A\nserver = s\nport = 6697\nnickname = n\nssl_enabled = True\n"
        save("A", base + f"custom_sound_file = {self.chosen}\n")
        self.assertEqual(config_store.read_server_settings("A").get("IRC", "custom_sound_file"), self.chosen)
        save("B", base.replace("= A", "= B"))
        self.assertEqual(config_store.read_server_settings("B").get("IRC", "custom_sound_file"), "")


class Form(unittest.TestCase):
    def form(self, text):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QWidget
        from rudechat4.GUI.rude_config_server import RudeConfigServer
        self.app = QApplication.instance() or QApplication([])
        temporary_settings(self)
        save("Home", "[IRC]\nserver_name = Home\nserver = s\nport = 6697\nnickname = n\nssl_enabled = True\n" + text)
        self.parent = QWidget()
        return RudeConfigServer(self.parent, "Home", lambda: None)

    def test_the_field_follows_the_custom_sounds_box(self):
        form = self.form("custom_sounds = False\n")
        field = form.entries[("IRC", "custom_sound_file")]
        self.assertFalse(field.isEnabled())
        form.entries[("IRC", "custom_sounds")].setChecked(True)
        self.assertTrue(field.isEnabled())

    def test_a_missing_file_is_refused_on_save(self):
        form = self.form("custom_sounds = True\n")
        form.entries[("IRC", "custom_sound_file")].setText("/no/such/ping.wav")
        with mock.patch("rudechat4.GUI.rude_config_gui.QMessageBox.warning") as warning:
            self.assertFalse(form.save_config())
        self.assertIn("doesn't exist", warning.call_args.args[2])

    def test_a_good_file_is_saved(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "ping.wav")
        open(path, "wb").close()
        form = self.form("custom_sounds = True\n")
        form.entries[("IRC", "custom_sound_file")].setText(path)
        form.save_config()
        self.assertEqual(config_store.read_server_settings("Home").get("IRC", "custom_sound_file"), path)


if __name__ == "__main__":
    unittest.main()
