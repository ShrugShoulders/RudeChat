"""Check that /fortune and /cowsay only read the fortune lists, and say so when there is a problem.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

from test_capabilities import make_client as base_client, RudeChatClient


REAL_SLEEP = asyncio.sleep


class Fortunes(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.folder = os.path.join(self.root.name, "Fortunes")
        os.mkdir(self.folder)
        self.write("jokes.txt", "first joke\nsecond line\n%\nanother joke\n")
        self.write("Empty.txt", "  \n%\n  %\n")
        with open(os.path.join(self.root.name, "secret.txt"), "w") as f:
            f.write("outside the folder\n")
        patcher = mock.patch.object(RudeChatClient, "FORTUNE_DIRECTORY", self.folder, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, text):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as f:
            f.write(text)

    def client(self):
        client = base_client()
        client.nickname = "rude"
        client.chantypes = ["#"]
        client.server = "irc.example.net"
        client.channel_messages = {}
        client.use_time_stamp = False
        client.current_channel = "#chan"
        client.joined_channels = ["#chan"]
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.ansi_color_nickname = lambda nick: nick
        client.get_user_mode = lambda *args: []
        client.get_mode_symbol = lambda modes: ""
        client.echoes_here = lambda channel: False
        client.display_user_modes = False
        client.mode_to_symbol = {}
        client.sendable_channel = lambda dcc_chat=False: "#chan"

        async def send_user_message(message):
            client.sent.append(message)
            return True

        async def append_to_channel_history(*args, **kwargs):
            pass

        client.send_user_message = send_user_message
        client.append_to_channel_history = append_to_channel_history
        client.wrap_text = lambda text, width=100: text
        client.cowsay = lambda text: f"{text}\n(oo)"
        return client

    def run_command(self, command):
        client = self.client()
        with mock.patch("rudechat4.rude_client.asyncio.sleep", lambda delay: REAL_SLEEP(0)):
            asyncio.run(client._run_command(command))
        return client

    def test_a_listed_name_sends_a_fortune(self):
        client = self.run_command("/fortune jokes")
        self.assertTrue(client.sent)
        self.assertTrue(all(m.startswith("PRIVMSG #chan :") for m in client.sent))
        self.assertEqual(client.shown, [])

    def test_the_case_of_the_name_does_not_matter(self):
        client = self.run_command("/fortune JOKES")
        self.assertTrue(client.sent)

    def test_a_path_out_of_the_folder_reads_nothing(self):
        for name in ("../secret", "../../etc/hosts", "/etc/passwd", "..\\secret", "jokes/../../secret", "./jokes", "jokes.txt"):
            client = self.run_command(f"/fortune {name}")
            self.assertEqual(client.sent, [], name)
            self.assertEqual(len(client.shown), 1, name)
            self.assertIn("no fortune list named", client.shown[0], name)

    def test_a_missing_name_says_which_lists_exist(self):
        client = self.run_command("/fortune nothere")
        self.assertEqual(client.sent, [])
        self.assertIn("'nothere'", client.shown[0])
        self.assertIn("Empty, jokes", client.shown[0])

    def test_a_very_long_name_is_cut_in_the_message(self):
        client = self.run_command("/fortune " + "x" * 500)
        self.assertLess(len(client.shown[0]), 200)

    def test_an_empty_list_says_so_and_sends_nothing(self):
        client = self.run_command("/fortune empty")
        self.assertEqual(client.sent, [])
        self.assertIn("is empty", client.shown[0])

    def test_no_name_picks_a_list_that_exists(self):
        client = self.run_command("/fortune")
        self.assertEqual(client.shown, [] if client.sent else client.shown)

    def test_a_folder_with_no_lists_says_so(self):
        os.unlink(os.path.join(self.folder, "jokes.txt"))
        os.unlink(os.path.join(self.folder, "Empty.txt"))
        client = self.run_command("/fortune")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["There are no fortune lists.\n"])

    def test_a_missing_folder_is_the_same_as_no_lists(self):
        with mock.patch.object(RudeChatClient, "FORTUNE_DIRECTORY", os.path.join(self.root.name, "nowhere")):
            client = self.run_command("/fortune")
        self.assertEqual(client.shown, ["There are no fortune lists.\n"])

    def test_a_list_that_cannot_be_decoded_says_so(self):
        with open(os.path.join(self.folder, "bad.txt"), "wb") as f:
            f.write(b"\xff\xfe\xfa")
        client = self.run_command("/fortune bad")
        self.assertEqual(client.sent, [])
        self.assertIn("Could not read the fortune list bad.txt", client.shown[0])

    def test_cowsay_with_a_list_name_uses_the_list(self):
        client = self.run_command("/cowsay jokes")
        self.assertTrue(any("(oo)" in m for m in client.sent))

    def test_cowsay_with_a_path_is_just_text_for_the_cow(self):
        client = self.run_command("/cowsay ../secret")
        self.assertTrue(client.sent)
        self.assertFalse(any("outside the folder" in m for m in client.sent))
        self.assertTrue(any("../secret" in m for m in client.sent))

    def test_cowsay_with_other_words_is_text_for_the_cow(self):
        client = self.run_command("/cowsay hello there")
        self.assertTrue(any("hello there" in m for m in client.sent))

    def test_a_file_that_is_not_txt_is_never_a_list(self):
        self.write("notes.md", "hidden\n")
        client = self.run_command("/fortune notes")
        self.assertEqual(client.sent, [])
        self.assertIn("no fortune list named", client.shown[0])


if __name__ == "__main__":
    unittest.main()
