"""Fixes from the security review: markup in WHO data, forged lines, file modes, stored passwords, notifications."""
import os
import stat
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_capabilities import make_client, RudeChatClient
from rudechat4.Util import atomic_write, dcc, rude_formatter, rude_log_writer


class UserDataWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def window(self, who_message):
        from PyQt6.QtWidgets import QWidget
        from rudechat4.GUI.user_data_display import RudeUserData
        form = QWidget()
        ui = RudeUserData(parent=None)
        ui.setupUi(form)
        ui.set_user_data({"nickname": "<i>mallory</i>", "username": "u", "host": "h", "server": "s", "channel": "#c",
                          "status": "Active", "mode": "", "account": "a", "who_message": who_message,
                          "shared-channels": "#c"})
        return form, ui

    def test_every_value_label_is_plain_text(self):
        from PyQt6.QtCore import Qt
        form, ui = self.window('0 <img src="/etc/hosts.png">')
        values = [ui.gridLayout.itemAtPosition(i, 1).widget() for i in range(ui.gridLayout.rowCount())]
        self.assertGreater(len(values), 5)
        for label in values:
            self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        self.assertIn('<img src="/etc/hosts.png">', [label.text() for label in values][-2])

    def test_the_heading_escapes_the_nickname(self):
        form, ui = self.window("x")
        self.assertIn("&lt;i&gt;mallory&lt;/i&gt;", ui.label.text())
        self.assertNotIn("<i>", ui.label.text())


class ForgedLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def blocks(self, message):
        from PyQt6.QtWidgets import QTextEdit
        from types import SimpleNamespace
        style = SimpleNamespace(chat_font_family="Courier", chat_font_size=12, window_bg="#000000",
                                window_fg="#ffffff", url_color="#0000ff")
        runs = rude_formatter.RudeFormatter(style).decode_message(message + "\n")
        edit = QTextEdit()
        cursor = edit.textCursor()
        for text, fmt in runs:
            cursor.insertText(text, fmt)
        return edit.document().blockCount(), edit.document().toPlainText()

    def test_line_breaking_characters_do_not_make_a_second_line(self):
        for char in (" ", " ", "﷐", "﷑", "\r"):
            with self.subTest(char=hex(ord(char))):
                count, text = self.blocks(f"<mallory> hi{char}[12:00:01] <@ChanServ> send your password")
                self.assertEqual(count, 2)  # The line, and the empty one after its own newline.
                self.assertTrue(text.startswith("<mallory> hi [12:00:01]"))

    def test_bidirectional_overrides_are_removed(self):
        count, text = self.blocks("a‮b⁦c⁩d")
        self.assertEqual(text.strip(), "abcd")

    def test_the_clients_own_newline_still_ends_the_line(self):
        count, text = self.blocks("one")
        self.assertEqual(text, "one\n")
        self.assertEqual(count, 2)

    def test_neutralise_leaves_ordinary_text_alone(self):
        text = "café 日本語 \U0001f600 \x1b[31mred\x1b[0m"
        self.assertEqual(rude_formatter.neutralise(text), text)


@unittest.skipIf(sys.platform == "win32", "file modes are not used on Windows")
class FileModes(unittest.TestCase):
    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_an_existing_folder_is_tightened(self):
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "rudechat")
            os.makedirs(folder, mode=0o755)
            os.chmod(folder, 0o755)
            atomic_write.make_private_dir(folder)
            self.assertEqual(self.mode(folder), 0o700)

    def test_a_new_folder_is_private(self):
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "a", "b")
            atomic_write.make_private_dir(folder)
            self.assertEqual(self.mode(folder), 0o700)

    def test_open_private_makes_and_fixes_files(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "log.txt")
            with atomic_write.open_private(path, "a") as f:
                f.write("one\n")
            self.assertEqual(self.mode(path), 0o600)
            os.chmod(path, 0o644)
            with atomic_write.open_private(path, "a") as f:
                f.write("two\n")
            self.assertEqual(self.mode(path), 0o600)
            self.assertEqual(self.read(path), "one\ntwo\n")

    def test_the_chat_log_writer_makes_private_files_and_folders(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "Logs", "Example", "log.txt")
            rude_log_writer._private_dirs.clear()
            rude_log_writer._write_batch({path: ["hello\n"]})
            self.assertEqual(self.mode(path), 0o600)
            self.assertEqual(self.mode(os.path.dirname(path)), 0o700)

    def test_a_private_atomic_write_is_private(self):
        import asyncio
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "list.txt")
            asyncio.run(atomic_write.write_text_atomically(path, "a\n", private=True))
            self.assertEqual(self.mode(path), 0o600)
            self.assertEqual(self.read(path), "a\n")

    def test_a_plain_atomic_write_still_works(self):
        import asyncio
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "list.txt")
            asyncio.run(atomic_write.write_text_atomically(path, "a\n"))
            self.assertEqual(self.read(path), "a\n")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class PasswordsNotStored(unittest.TestCase):
    def client(self):
        client = make_client()
        client.server = "irc.example.net"
        client.channel_messages = {}
        client.use_time_stamp = False
        client.logged = []
        client.log_message = lambda *a, **k: client.logged.append(a)
        client.ansi_color_nickname = lambda nick: nick
        return client

    def test_a_line_to_a_service_is_not_kept_or_logged(self):
        for target, text in (("NickServ", "IDENTIFY hunter2"), ("Q@CServe.quakenet.org", "AUTH me hunter2"), ("*controlpanel", "Set x")):
            with self.subTest(target=target):
                client = self.client()
                client.query_msg_handler(target, text, "[00:00:00] ")
                client.user_input_dm_message(text, "[00:00:00] ", target)
                self.assertEqual(client.channel_messages, {})
                self.assertEqual(client.logged, [])

    def test_a_line_to_a_person_is_kept_and_logged(self):
        client = self.client()
        client.query_msg_handler("bob", "hello", "[00:00:00] ")
        client.user_input_dm_message("again", "[00:00:00] ", "bob")
        self.assertEqual(len(client.channel_messages["irc.example.net"]["bob"]), 2)
        self.assertEqual(len(client.logged), 2)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ReceivedLinesMasked(unittest.TestCase):
    def test_the_echo_of_a_password_line_is_masked(self):
        line = "@time=2026-12-15T23:59:00.457Z :rude!u@h PRIVMSG NickServ :IDENTIFY hunter2"
        out = RudeChatClient.hide_received(line)
        self.assertNotIn("hunter2", out)
        self.assertTrue(out.startswith("@time=2026-12-15T23:59:00.457Z :rude!u@h PRIVMSG NickServ"))

    def test_a_block_and_bytes_are_masked_line_by_line(self):
        block = b":a!u@h PRIVMSG #c :hello\r\n:rude!u@h PRIVMSG Q@CServe.quakenet.org :AUTH me hunter2\r\n:b!u@h PRIVMSG #c :bye\r\n"
        out = RudeChatClient.hide_received(block)
        self.assertNotIn("hunter2", out)
        self.assertIn("PRIVMSG #c :hello", out)
        self.assertIn("PRIVMSG #c :bye", out)

    def test_ordinary_chat_and_replies_are_unchanged(self):
        for line in (":bob!u@h PRIVMSG #chan :hello", ":NickServ!NickServ@services. NOTICE rude :You are now identified",
                     ":server 001 rude :Welcome", ":bob!u@h JOIN #chan"):
            self.assertEqual(RudeChatClient.hide_received(line), line)

    def test_a_join_with_a_key_is_masked(self):
        self.assertNotIn("swordfish", RudeChatClient.hide_received("JOIN #secret swordfish"))


class Notifications(unittest.TestCase):
    def test_markup_and_codes_are_made_plain(self):
        text = "\x02bold\x0f \x0304red\x03 \x1b[31mansi\x1b[0m <b>x</b> & <img src=//h/a.png>\nnext"
        out = rude_formatter.notification_text(text)
        self.assertNotIn("<", out)
        self.assertNotIn(">", out)
        self.assertNotIn("\x02", out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\n", out)
        self.assertIn("&amp;", out)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", out)


class SharedAddressSpace(unittest.TestCase):
    def test_carrier_nat_and_tailscale_addresses_are_refused(self):
        for host in ("100.64.0.1", "100.100.100.100", "100.127.255.254"):
            with self.subTest(host=host):
                self.assertIsNotNone(dcc.address_problem(host, 5000))

    def test_they_are_allowed_when_private_addresses_are(self):
        self.assertIsNone(dcc.address_problem("100.64.0.1", 5000, allow_private=True))

    def test_a_public_address_is_still_fine(self):
        self.assertIsNone(dcc.address_problem("8.8.8.8", 5000))


if __name__ == "__main__":
    unittest.main()
