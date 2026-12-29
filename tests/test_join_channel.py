"""Check joining a channel and sending a line when the write fails or is slow.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient


class FakeWriter:
    """Stands in for the stream writer. ``drain_error`` is raised when the line is drained."""
    def __init__(self, drain_error=None, closing=False):
        self.lines = []
        self.drain_error = drain_error
        self.closing = closing

    def write(self, data):
        self.lines.append(data.decode())

    async def drain(self):
        if self.drain_error is not None:
            raise self.drain_error

    def is_closing(self):
        return self.closing


def make_client(**settings):
    client = base_client(**settings)
    client.is_connected = True
    client.server = "irc.example.net"
    client.casemapping = "rfc1459"
    client.chantypes = ["#", "&"]
    client.channellen = 0
    client.chan_limit = 0
    client.joined_channels = []
    client.channel_messages = {}
    client.channel_keys = {}
    client.pending_join_keys = {}
    client.switch_on_join = set()
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.update_gui_channel_list = lambda: None
    client.is_valid_channel = lambda channel: True
    return client


def with_real_send(client, writer):
    """Use the real send_message, writing to ``writer``."""
    client.writer = writer
    client.send_message = RudeChatClient.send_message.__get__(client)
    return client


def own_join(client, channel):
    client.note_hostmask = lambda *args: None
    client.update_nickname_colors = lambda *args, **kwargs: None
    client.ansi_color_nickname = lambda nick: nick
    client.extended_join = False
    client.friends = type("Friends", (), {"friend_online": lambda self, channel, nick: None})()
    client.prtcl_JOIN(irctokens.tokenise(f":rude!u@h JOIN {channel}"))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class JoinWhenTheWriteFails(unittest.TestCase):
    def failing_client(self):
        client = with_real_send(make_client(), None)  # No connection: send_message returns False.
        return client

    def test_a_failed_write_adds_no_channel(self):
        client = self.failing_client()
        asyncio.run(client.join_channel("#secret", "hunter2"))
        self.assertEqual(client.joined_channels, [])
        self.assertEqual(client.channel_messages, {})
        self.assertIn("Could not send the join for #secret.\n", client.shown)

    def test_a_failed_write_keeps_no_key(self):
        client = self.failing_client()
        asyncio.run(client.join_channel("#secret", "hunter2"))
        self.assertEqual(client.channel_keys, {})
        self.assertEqual(client.pending_join_keys, {})

    def test_a_connection_error_adds_no_channel(self):
        client = with_real_send(make_client(), FakeWriter(drain_error=ConnectionResetError("reset")))
        asyncio.run(client.join_channel("#x"))
        self.assertEqual(client.joined_channels, [])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class JoinKeys(unittest.TestCase):
    def test_a_key_is_pending_until_the_server_lets_us_in(self):
        client = make_client()
        asyncio.run(client.join_channel("#Secret", "hunter2"))
        self.assertEqual(client.sent, ["JOIN #Secret hunter2"])
        self.assertEqual(client.pending_join_keys, {"#secret": "hunter2"})
        self.assertEqual(client.channel_keys, {})

    def test_our_own_join_keeps_the_key(self):
        client = make_client()
        asyncio.run(client.join_channel("#Secret", "hunter2"))
        own_join(client, "#Secret")
        self.assertEqual(client.channel_keys, {"#secret": "hunter2"})
        self.assertEqual(client.pending_join_keys, {})

    def test_someone_elses_join_keeps_nothing(self):
        client = make_client()
        asyncio.run(client.join_channel("#secret", "hunter2"))
        client.note_hostmask = lambda *args: None
        client.update_nickname_colors = lambda *args, **kwargs: None
        client.ansi_color_nickname = lambda nick: nick
        client.extended_join = False
        client.friends = type("Friends", (), {"friend_online": lambda self, channel, nick: None})()
        client.show_full_hostmask = False
        client.show_join_part_quit_nick = False
        client.current_channel = "#other"
        client.gui.popped_out_channels = {}
        client.update_user_selector_list = lambda channel: None
        client.sort_users = lambda users, channel: users
        client.channel_users = {}
        client.prtcl_JOIN(irctokens.tokenise(":bob!u@h JOIN #secret"))
        self.assertEqual(client.channel_keys, {})

    def test_a_refused_join_forgets_the_pending_key(self):
        client = make_client()
        asyncio.run(client.join_channel("#secret", "wrong"))
        client.add_server_message = lambda text, in_view=False: None
        client.m_prtcl_ChannelJoinUnable(irctokens.tokenise(":s 471 rude #secret :Cannot join channel (+l)"))
        self.assertEqual(client.pending_join_keys, {})
        own_join(client, "#secret")
        self.assertEqual(client.channel_keys, {})

    def test_a_later_try_does_not_inherit_an_earlier_pending_key(self):
        client = make_client()
        asyncio.run(client.join_channel("#secret", "typo"))
        client.joined_channels.clear()  # The server never answered. Try again without a key.
        asyncio.run(client.join_channel("#secret"))
        own_join(client, "#secret")
        self.assertEqual(client.channel_keys, {})

    def test_a_remembered_key_is_used_on_a_rejoin(self):
        client = make_client()
        asyncio.run(client.join_channel("#Secret", "hunter2"))
        own_join(client, "#Secret")
        client.joined_channels.clear()
        asyncio.run(client.join_channel("#secret"))
        self.assertEqual(client.sent[-1], "JOIN #secret hunter2")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class JoinCase(unittest.TestCase):
    def test_the_same_channel_in_another_case_is_not_joined_twice(self):
        client = make_client()
        client.joined_channels = ["#Foo"]
        asyncio.run(client.join_channel("#foo"))
        self.assertEqual(client.sent, [])
        self.assertEqual(client.joined_channels, ["#Foo"])
        self.assertEqual(client.shown, ["You are already in channel #Foo.\n"])

    def test_brackets_follow_the_servers_case_mapping(self):
        client = make_client()
        client.joined_channels = ["#a[b]"]
        asyncio.run(client.join_channel("#A{B}"))
        self.assertEqual(client.sent, [])

    def test_a_different_channel_is_joined(self):
        client = make_client()
        client.joined_channels = ["#foo"]
        asyncio.run(client.join_channel("#bar"))
        self.assertEqual(client.sent, ["JOIN #bar"])
        self.assertEqual(client.joined_channels, ["#foo", "#bar"])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class SlowDrain(unittest.TestCase):
    def slow(self, closing=False):
        client = with_real_send(make_client(), FakeWriter(drain_error=TimeoutError(), closing=closing))
        client.log_on = False
        return client

    def test_a_drain_timeout_on_an_open_connection_counts_as_sent(self):
        client = self.slow()
        self.assertTrue(asyncio.run(client.send_message("PRIVMSG #x :hi")))
        self.assertEqual(client.writer.lines, ["PRIVMSG #x :hi\r\n"])
        self.assertTrue(any("connection is slow" in text for text in client.shown))

    def test_a_drain_timeout_does_not_make_the_user_send_the_line_again(self):
        client = self.slow()
        client.user_send_failed = False
        self.assertTrue(asyncio.run(client.send_user_message("hello")))
        self.assertFalse(client.user_send_failed)

    def test_a_drain_timeout_on_a_closing_connection_is_a_failure(self):
        client = self.slow(closing=True)
        self.assertFalse(asyncio.run(client.send_message("PRIVMSG #x :hi")))
        self.assertTrue(any("Cannot send message" in text for text in client.shown))

    def test_a_reset_connection_is_still_a_failure(self):
        client = with_real_send(make_client(), FakeWriter(drain_error=ConnectionResetError("reset")))
        self.assertFalse(asyncio.run(client.send_message("PRIVMSG #x :hi")))

    def test_no_connection_is_still_a_failure(self):
        client = with_real_send(make_client(), None)
        self.assertFalse(asyncio.run(client.send_message("PRIVMSG #x :hi")))


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class JoinCommandWho(unittest.TestCase):
    """/join sends no WHO of its own: the channel is asked about once it is on screen."""
    def client(self):
        client = make_client()
        client.cap_who_for_chan = []
        client.gui.highlight_who_channels = lambda: None
        client.gui.update_channel_label = lambda: None

        async def send_who(target):
            client.sent.append(f"WHO {target}")
        client.send_who = send_who
        return client

    def join(self, client, command="/join #x"):
        asyncio.run(client._run_command(command))

    def test_a_real_join_sends_no_who(self):
        client = self.client()
        self.join(client)
        self.assertEqual(client.sent, ["JOIN #x"])
        self.assertEqual(client.cap_who_for_chan, [])

    def test_a_join_with_a_key_sends_the_key(self):
        client = self.client()
        self.join(client, "/join #x hunter2")
        self.assertEqual(client.sent, ["JOIN #x hunter2"])

    def test_already_in_the_channel(self):
        client = self.client()
        client.joined_channels = ["#x"]
        self.join(client)
        self.assertEqual(client.sent, [])
        self.assertEqual(client.cap_who_for_chan, [])

    def test_already_in_the_channel_in_another_case(self):
        client = self.client()
        client.joined_channels = ["#X"]
        self.join(client)
        self.assertEqual(client.sent, [])

    def test_an_invalid_name(self):
        client = self.client()
        client.is_valid_channel = lambda channel: False
        self.join(client, "/join nochannel")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.cap_who_for_chan, [])

    def test_the_channel_limit(self):
        client = self.client()
        client.chan_limit = 1
        client.joined_channels = ["#a"]
        self.join(client)
        self.assertEqual(client.sent, [])
        self.assertEqual(client.cap_who_for_chan, [])

    def test_a_failed_write(self):
        client = self.client()

        async def failing(message):
            return False
        client.send_message = failing
        self.join(client)
        self.assertEqual(client.sent, [])
        self.assertEqual(client.cap_who_for_chan, [])

    def test_not_connected(self):
        client = self.client()
        client.is_connected = False
        self.join(client)
        self.assertEqual(client.sent, [])

    def test_join_channel_says_whether_it_sent(self):
        client = self.client()
        self.assertTrue(asyncio.run(client.join_channel("#x")))
        self.assertFalse(asyncio.run(client.join_channel("#x")))  # Now already in it.
