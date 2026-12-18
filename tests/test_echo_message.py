import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import irctokens
from test_capabilities import make_client, RudeChatClient


def echo_client(echo=True):
    """A client in #x, with what it shows (``shown``) and writes to the log (``logged``) recorded."""
    client = make_client()
    client.shown, client.logged = [], []
    client.use_time_stamp = False
    client.current_channel = "#x"
    client.server = "example.net"
    client.channel_messages = {}
    client.joined_channels = ["#x"]
    client.dm_list = []
    client.cap_who_for_chan = []
    client.green_text = False
    client.display_user_modes = True
    client.mentions = {}
    client.use_emojis = False
    client.away_users_dict = {}
    client.statusmsg = ""
    client.gui.irc_client = client
    client.gui.popped_out_channels = {}
    client.gui.pop_out_windows = {}
    client.ansi_color_nickname = lambda nick: nick
    client.color_message_mentions = lambda channel, text: text
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.log_message = lambda *a, **k: client.logged.append((a, k))
    client.update_gui_channel_list = lambda: None

    async def save_dm_list():
        pass

    client.save_dm_list = save_dm_list
    if echo:
        client.enabled_caps.add("echo-message")
    return client


def privmsg(line):
    return irctokens.tokenise(line)


class Capabilities(unittest.TestCase):
    def test_both_are_requested(self):
        self.assertIn("echo-message", RudeChatClient.CAP_EXTRAS)
        self.assertIn("message-tags", RudeChatClient.CAP_EXTRAS)

    def test_they_are_asked_for_when_the_server_lists_them(self):
        client = make_client()
        client.cap_read_list("echo-message message-tags batch")
        self.assertEqual(sorted(client.cap_extras_wanted()), ["batch", "echo-message", "message-tags"])


class EchoedLines(unittest.TestCase):
    def test_a_channel_echo_is_shown_stored_and_logged_once(self):
        client = echo_client()
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG #x :hello")))
        self.assertEqual(client.shown, ["<rude> hello\n"])
        self.assertEqual(client.channel_messages["example.net"]["#x"], ["<rude> hello\n"])
        (args, kwargs), = client.logged
        self.assertEqual(args, ("Example", "#x", "rude", "hello"))
        self.assertTrue(kwargs["is_sent"])

    def test_the_sender_is_compared_without_regard_to_case(self):
        client = echo_client()
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":RUDE!u@h PRIVMSG #x :hello")))
        self.assertEqual(client.shown, ["<rude> hello\n"])

    def test_an_echoed_private_message_goes_in_the_tab_of_the_other_person(self):
        client = echo_client()
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG alice :psst")))
        self.assertEqual(client.channel_messages["example.net"]["alice"], ["<rude> psst\n"])
        self.assertNotIn("rude", client.channel_messages["example.net"])
        self.assertIn("alice", client.joined_channels)
        self.assertEqual(client.shown, [])  # alice's tab is not the one on screen

    def test_an_echoed_private_message_shows_when_that_tab_is_open(self):
        client = echo_client()
        client.current_channel = "alice"
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG alice :psst")))
        self.assertEqual(client.shown, ["<rude> psst\n"])

    def test_an_echoed_action_is_shown_as_an_action(self):
        client = echo_client()
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG #x :\x01ACTION waves\x01")))
        self.assertEqual(client.shown, ["* rude waves\n"])
        (args, kwargs), = client.logged
        self.assertTrue(kwargs["is_action"])

    def test_a_ctcp_request_we_sent_is_not_shown(self):
        client = echo_client()
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG bob :\x01VERSION\x01")))
        self.assertEqual((client.shown, client.logged), ([], []))

    def test_a_line_to_services_is_never_drawn_so_a_password_stays_off_screen(self):
        client = echo_client()
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG NickServ :IDENTIFY hunter2")))
        self.assertEqual((client.shown, client.logged, client.channel_messages), ([], [], {}))

    def test_an_echoed_notice_is_not_treated_as_incoming(self):
        client = echo_client()
        client.prtcl_NOTICE(privmsg(":rude!u@h NOTICE bob :hi"))
        self.assertEqual(client.shown, [])

    def test_a_line_from_someone_else_still_takes_the_normal_route(self):
        client = echo_client()
        seen = []

        async def handle_channel_message(*args, **kwargs):
            seen.append(args[1])

        async def notify(*args, **kwargs):
            pass

        client.handle_channel_message = handle_channel_message
        client.notify_user_if_mentioned = notify
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":alice!u@h PRIVMSG #x :hi")))
        self.assertEqual(seen, ["#x"])
        self.assertEqual(client.shown, [])

    def test_the_msgid_is_remembered_per_target(self):
        client = echo_client()
        asyncio.run(client.prtcl_PRIVMSG(privmsg("@msgid=abc123 :rude!u@h PRIVMSG #X :hi")))
        self.assertEqual(client.last_msgid, {"#x": "abc123"})


class NoDoubleLines(unittest.TestCase):
    """What the sending site draws, and what the echo adds, for the same line."""

    def sent_line(self, client):
        asyncio.run(client.send_message_chunks(["hello"], "#x", ""))
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG #x :hello"))) if client.echo_message_active() else None
        return client

    def test_with_echo_message_the_line_appears_once(self):
        client = self.sent_line(echo_client(echo=True))
        self.assertEqual(client.shown, ["<rude> hello\n"])
        self.assertEqual(client.channel_messages["example.net"]["#x"], ["<rude> hello\n"])
        self.assertEqual(len(client.logged), 1)

    def test_without_it_the_sender_draws_the_line_once(self):
        client = self.sent_line(echo_client(echo=False))
        self.assertEqual(client.shown, ["<rude> hello\n"])
        self.assertEqual(client.channel_messages["example.net"]["#x"], ["<rude> hello\n"])
        self.assertEqual(len(client.logged), 1)

    def test_with_echo_message_a_me_line_appears_once(self):
        client = echo_client()

        async def activity():
            pass

        client.register_user_activity = activity
        asyncio.run(client.cmd_me(["me", "waves"]))
        asyncio.run(client.prtcl_PRIVMSG(privmsg(":rude!u@h PRIVMSG #x :\x01ACTION waves\x01")))
        self.assertEqual(client.shown, ["* rude waves\n"])
        self.assertEqual(len(client.logged), 1)

    def test_without_it_a_me_line_is_drawn_by_cmd_me(self):
        client = echo_client(echo=False)

        async def activity():
            pass

        client.register_user_activity = activity
        asyncio.run(client.cmd_me(["me", "waves"]))
        self.assertEqual(client.shown, ["* rude waves\n"])
        self.assertEqual(len(client.logged), 1)

    def test_a_dcc_chat_line_is_still_drawn_by_the_sender(self):
        client = echo_client()
        client.joined_channels.append("=bob")

        async def dcc(channel, line, action=False):
            return True

        client.send_dcc_chat_line = dcc
        asyncio.run(client.send_message_chunks(["hi"], "=bob", ""))
        self.assertEqual(len(client.logged), 1)

    def test_a_password_in_msg_is_not_printed_under_echo_message(self):
        client = echo_client()
        client.open_dm = lambda nick: None
        asyncio.run(client.command_parser("/msg NickServ IDENTIFY hunter2"))
        self.assertEqual(client.sent, ["PRIVMSG NickServ :IDENTIFY hunter2"])
        self.assertTrue(client.shown)
        self.assertFalse(any("hunter2" in text for text in client.shown))
        self.assertEqual(client.channel_messages, {})


if __name__ == "__main__":
    unittest.main()
