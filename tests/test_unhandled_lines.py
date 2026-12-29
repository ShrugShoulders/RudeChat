"""Check how RudeChatClient shows server lines it has no handler for. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import irctokens

try:
    from rudechat4.rude_client import RudeChatClient
except ImportError as e:  # PyQt6 or another GUI dependency is missing.
    RudeChatClient = None
    IMPORT_ERROR = e


def make_client():
    client = RudeChatClient.__new__(RudeChatClient)
    client.shown = []
    client.server_messages = []
    client.sent = []
    client.log_on = False
    client.server = "irc.example.net"
    client.server_name = "Example"
    client.nickname = "rude"
    client.chantypes = ["#", "&"]
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.add_server_message = lambda text, in_view=False: client.server_messages.append(text)
    client.handle_server_message = lambda line: client.server_messages.append(line + "\n")

    async def send_message(message):
        client.sent.append(message)
        return True

    client.send_message = send_message
    return client


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class UnhandledLines(unittest.TestCase):
    def handle(self, client, line):
        client.prtcl_unhandled(irctokens.tokenise(line), line)

    def test_error_numeric_from_another_node_name_is_shown(self):
        client = make_client()
        self.handle(client, ":zinc.example.net 421 rude FOO :Unknown command")
        self.assertEqual(client.shown, ["Example: FOO: Unknown command\n"])
        self.assertEqual(client.server_messages, ["Example: FOO: Unknown command\n"])

    def test_tagged_line_is_shown(self):
        client = make_client()
        self.handle(client, "@time=2026-01-01T00:00:00.000Z :zinc.example.net 481 rude :Permission Denied")
        self.assertEqual(client.shown, ["Example: Permission Denied\n"])

    def test_info_numeric_goes_to_the_server_window_only(self):
        client = make_client()
        self.handle(client, ":zinc.example.net 351 rude ircd-1.0 zinc.example.net :a server")
        self.assertEqual(client.shown, [])
        self.assertEqual(client.server_messages, ["Example: ircd-1.0 zinc.example.net: a server\n"])

    def test_sasl_nick_locked_counts_as_an_error(self):
        client = make_client()
        self.handle(client, ":zinc.example.net 902 rude :You must use a nick assigned to you")
        self.assertEqual(client.shown, ["Example: You must use a nick assigned to you\n"])

    def test_numeric_with_no_text_is_not_empty(self):
        client = make_client()
        self.handle(client, ":zinc.example.net 999 rude")
        self.assertEqual(client.server_messages, ["Example: 999\n"])

    def test_forwarding_numeric_shows_both_channels(self):
        client = make_client()
        self.handle(client, ":zinc.example.net 470 rude #old #new :Forwarding to another channel")
        self.assertEqual(client.shown, ["Example: #old #new: Forwarding to another channel\n"])

    def test_unknown_command_from_a_server_is_shown_raw(self):
        client = make_client()
        self.handle(client, ":zinc.example.net FOO bar")
        self.assertEqual(client.server_messages, [":zinc.example.net FOO bar\n"])

    def test_unknown_command_from_a_user_is_not_shown(self):
        client = make_client()
        self.handle(client, ":nick!user@host FOO bar")
        self.assertEqual(client.server_messages, [])
        self.assertEqual(client.shown, [])

    def test_error_numeric_check(self):
        check = RudeChatClient._is_error_numeric
        for command in ("421", "437", "524", "902", "904"):
            self.assertTrue(check(command), command)
        for command in ("351", "399", "600", "903", "PRIVMSG", "42"):
            self.assertFalse(check(command), command)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class NoTopic(unittest.TestCase):
    def test_331_clears_the_stored_topic_and_label(self):
        class Label:
            text = "Topic: old"

            def setText(self, text):
                self.text = text

        class Gui:
            channel_topics = {"Example": {"#chan": "old"}}
            topic_label = Label()

        client = make_client()
        client.gui = Gui()
        client.current_channel = "#chan"
        client.pop_out_window = lambda channel: None
        client.is_displayed = lambda: True
        client.bprtcl_topic(irctokens.tokenise(":zinc.example.net 331 rude #chan :No topic is set"))
        self.assertEqual(client.gui.channel_topics["Example"]["#chan"], "")
        self.assertEqual(client.gui.topic_label.text, "Topic: ")
        self.assertEqual(client.shown, ["No topic is set\n"])


if __name__ == "__main__":
    unittest.main()
