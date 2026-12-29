"""A handler that raises must not stop the receive loop, and the failure must be easy to find."""
import asyncio
import unittest
from unittest import mock

import irctokens

from test_capabilities import make_client
from test_quit_reason import Chunks

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Util import config_store
from settings_helper import temporary_settings


def client_with_failing_privmsg():
    client = make_client(loop_running=True, use_colors=True, _rx_leftover="", reader=None)
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.add_server_message = lambda text, in_view=False: client.shown.append(text)
    client.handled = []

    async def privmsg(tokens, znc_privmsg=False):
        client.handled.append(tokens.params[-1])
        if tokens.params[-1] == "boom":
            raise KeyError("missing")

    client.prtcl_PRIVMSG = privmsg
    return client


class Failure(unittest.TestCase):
    def run_lines(self, lines):
        client = client_with_failing_privmsg()
        client.reader = Chunks(client, [lines.encode(), b""])

        async def reconnect(config_file):
            client.loop_running = False

        client.reconnect = reconnect
        with mock.patch("rudechat4.rude_client.asyncio.wait_for", lambda coro, timeout: coro):
            asyncio.run(client.handle_incoming_message("unused.rudeserver"))
        return client

    def test_the_loop_goes_on_after_a_failing_handler(self):
        with self.assertLogs(level="ERROR"):
            client = self.run_lines(":a!u@h PRIVMSG #c :boom\r\n:a!u@h PRIVMSG #c :after\r\n")
        self.assertEqual(client.handled, ["boom", "after"])

    def test_the_log_has_the_command_the_line_and_a_traceback(self):
        with self.assertLogs(level="ERROR") as logs:
            self.run_lines(":a!u@h PRIVMSG #c :boom\r\n")
        record = logs.records[0]
        self.assertIn("PRIVMSG", record.getMessage())
        self.assertIn(":boom", record.getMessage())
        self.assertIn("KeyError", record.getMessage())
        self.assertIsNotNone(record.exc_info)

    def test_the_user_is_told_once_per_command(self):
        with self.assertLogs(level="ERROR"):
            client = self.run_lines(":a!u@h PRIVMSG #c :boom\r\n:a!u@h PRIVMSG #c :boom\r\n")
        notes = [t for t in client.shown if "Could not handle a PRIVMSG" in t]
        self.assertEqual(len(notes), 1, client.shown)
        self.assertIn("KeyError", notes[0])

    def test_a_new_connection_may_tell_again(self):
        client = client_with_failing_privmsg()
        tokens = irctokens.tokenise(":a!u@h PRIVMSG #c :boom")
        with self.assertLogs(level="ERROR"):
            client.report_handler_failure(tokens, "x", KeyError("k"))
            client.cap_reset()
            client.report_handler_failure(tokens, "x", KeyError("k"))
        self.assertEqual(len([t for t in client.shown if "Could not handle" in t]), 2)

    def test_a_password_line_is_masked_in_the_log(self):
        client = client_with_failing_privmsg()
        tokens = irctokens.tokenise("PRIVMSG NickServ :identify hunter2")
        with self.assertLogs(level="ERROR") as logs:
            client.report_handler_failure(tokens, "PRIVMSG NickServ :identify hunter2", ValueError("x"))
        self.assertNotIn("hunter2", logs.output[0])


class Colours(unittest.TestCase):
    def test_a_saved_colour_is_selected_in_the_list(self):
        import json, os, tempfile
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from rudechat4.GUI.rude_colours import RudeColours
        self.app = QApplication.instance() or QApplication([])  # Kept, so it outlives the window's cleanup.
        temporary_settings(self)
        config_store.write_nickname_colors({"alice": "#111111", "carol": "#333333"})
        window = RudeColours(lambda: None)
        self.addCleanup(window.close)
        window.save_changes("bob", "#222222", adding=True)
        self.assertEqual(window.nicks_list.currentRow(), 2)
        self.assertEqual(window.nicks_list.item(2, 0).text(), "bob")


if __name__ == "__main__":
    unittest.main()
