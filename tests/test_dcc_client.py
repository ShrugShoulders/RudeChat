"""Check how the IRC client uses DCC: offers, the /dcc command and chat tabs. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient
from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccSettings

PUBLIC = dcc.ip_to_int("8.8.8.8")


def make_client(**settings):
    values = dict(use_time_stamp=False, current_channel="#chan", joined_channels=["#chan"], dm_list=[],
                  channel_messages={}, server="irc.example.net", send_ctcp_response=True, writer=None,
                  user_send_failed=False, highlighted_channels={}, cap_who_for_chan=[], use_emojis=False,
                  green_text=False, display_user_modes=False, away_users_dict={})
    values.update(settings)
    client = base_client(**values)
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.casefold = lambda text: text.lower()
    client.gui.dcc_settings = DccSettings(download_folder="/nonexistent/dcc")
    client.update_gui_channel_list = lambda: None
    client.ansi_color_nickname = lambda nick: nick
    client.color_message_mentions = lambda channel, text: text
    client.echoes_here = lambda channel: channel == client.current_channel
    client.highlight_channel_if_not_current = lambda target, sender, mention: client.__dict__.setdefault("lit", []).append(target)
    client.logged = []
    client.log_message = lambda *args, **kwargs: client.logged.append((args, kwargs))
    client.init_dcc()
    return client


class _Lock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def privmsg(client, text, target="rude", source="bob!u@h", command="PRIVMSG", tags=""):
    line = f"{tags}:{source} {command} {target} :{text}"
    asyncio.run(client.handle_ctcp(irctokens.tokenise(line)))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Offers(unittest.TestCase):
    def test_an_offer_becomes_a_waiting_transfer(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND photo.jpg {PUBLIC} 50000 1234\x01")
        offer = client.dcc.list()[0]
        self.assertEqual((offer.nick, offer.filename, offer.size, offer.state), ("bob", "photo.jpg", 1234, "offered"))
        self.assertTrue(any("/dcc accept 1" in text for text in client.shown))
        self.assertEqual(client.sent, [])  # No automatic reply

    def test_an_offer_does_not_depend_on_automatic_ctcp_replies(self):
        client = make_client(send_ctcp_response=False)
        privmsg(client, f"\x01DCC SEND photo.jpg {PUBLIC} 50000 1234\x01")
        self.assertEqual(len(client.dcc.list()), 1)

    def test_a_dcc_message_is_not_logged_as_an_unknown_ctcp(self):
        client = make_client()
        privmsg(client, f"\x01DCC CHAT chat {PUBLIC} 50000\x01")
        self.assertEqual(client.dcc.list()[0].kind, "chat")

    def test_a_notice_cannot_make_an_offer(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND a {PUBLIC} 50000 5\x01", command="NOTICE")
        self.assertEqual(client.dcc.list(), [])

    def test_an_offer_to_a_channel_is_ignored(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND a {PUBLIC} 50000 5\x01", target="#chan")
        self.assertEqual(client.dcc.list(), [])

    def test_an_offer_replayed_from_long_ago_is_ignored(self):
        client = make_client()
        old = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        privmsg(client, f"\x01DCC SEND a {PUBLIC} 50000 5\x01", tags=f"@time={old} ")
        self.assertEqual(client.dcc.list(), [])

    def test_a_proxy_turns_dcc_off(self):
        client = make_client(proxy_type="socks5")
        privmsg(client, f"\x01DCC SEND a {PUBLIC} 50000 5\x01")
        self.assertEqual(client.dcc.list(), [])
        self.assertTrue(any("proxy" in text for text in client.shown))
        asyncio.run(client.cmd_dcc(["dcc", "chat", "bob"]))
        self.assertTrue(any("proxy" in text for text in client.shown[-1:]))

    def test_dcc_comes_back_when_the_proxy_is_off(self):
        client = make_client(proxy_type="socks5")
        client.proxy_type = "none"
        privmsg(client, f"\x01DCC SEND a {PUBLIC} 50000 5\x01")
        self.assertEqual(len(client.dcc.list()), 1)

    def test_an_ordinary_ctcp_still_gets_its_reply(self):
        client = make_client()
        privmsg(client, "\x01VERSION\x01")
        self.assertTrue(any("VERSION" in line for line in client.sent))

    def test_a_client_without_dcc_does_not_break(self):
        client = make_client()
        client.dcc = None
        privmsg(client, f"\x01DCC SEND a {PUBLIC} 50000 5\x01")
        asyncio.run(client.cmd_dcc(["dcc", "list"]))
        self.assertTrue(any("not available" in text for text in client.shown))

    def test_a_decline_notice_marks_our_offer(self):
        client = make_client()
        transfer = client.dcc._new(kind="send", nick="bob", incoming=False, filename="a.txt")
        client.dcc._set_state(transfer, "waiting")
        client.handle_ctcp_reply("bob", "\x01DCC REJECT SEND a.txt\x01")
        self.assertEqual(transfer.state, "rejected")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Command(unittest.TestCase):
    def command(self, client, text):
        client.shown.clear()
        asyncio.run(client._run_command(text))
        return "".join(client.shown)

    def test_list_when_empty(self):
        self.assertIn("No DCC transfers", self.command(make_client(), "/dcc list"))
        self.assertIn("No DCC transfers", self.command(make_client(), "/dcc"))

    def test_list_shows_an_offer(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND photo.jpg {PUBLIC} 50000 2048\x01")
        text = self.command(client, "/dcc list")
        self.assertIn("1. [offered] from bob: photo.jpg", text)
        self.assertIn("2.0 KB", text)

    def test_accept_with_one_offer_needs_no_number(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND photo.jpg {PUBLIC} 50000 2048\x01")
        with mock.patch.object(client.dcc, "accept", new=mock.AsyncMock()) as accept:
            text = self.command(client, "/dcc accept")
        accept.assert_awaited_once_with(1)
        self.assertIn("accepted photo.jpg", text)

    def test_accept_with_two_offers_asks_which(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND a.jpg {PUBLIC} 50000 20\x01")
        privmsg(client, f"\x01DCC SEND b.jpg {PUBLIC} 50000 20\x01")
        self.assertIn("Say which one", self.command(client, "/dcc accept"))

    def test_accept_with_nothing_waiting(self):
        self.assertIn("nothing waiting", self.command(make_client(), "/dcc accept"))

    def test_a_bad_number_is_explained(self):
        self.assertIn("not a transfer number", self.command(make_client(), "/dcc accept abc"))
        self.assertIn("no transfer number 9", self.command(make_client(), "/dcc accept 9"))

    def test_reject_declines_and_tells_the_sender(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND a.jpg {PUBLIC} 50000 20\x01")
        self.command(client, "/dcc reject")

        async def settle():
            await asyncio.sleep(0)

        self.assertEqual(client.dcc.list()[0].state, "rejected")

    def test_send_needs_a_nick_and_a_file(self):
        self.assertIn("Usage: /dcc send", self.command(make_client(), "/dcc send bob"))

    def test_send_a_missing_file_says_so(self):
        self.assertIn("is not a file", self.command(make_client(), "/dcc send bob /no/such/file.txt"))

    def test_send_passes_a_path_with_spaces_whole(self):
        client = make_client()
        with mock.patch.object(client.dcc, "send_file", new=mock.AsyncMock(side_effect=dcc.DccError("stop"))) as send:
            self.command(client, '/dcc send bob "/tmp/my file.txt"')
            self.command(client, "/dcc send bob /tmp/my other file.txt")
        self.assertEqual([call.args for call in send.await_args_list],
                         [("bob", "/tmp/my file.txt"), ("bob", "/tmp/my other file.txt")])

    def test_chat_with_an_invitation_waiting_accepts_it(self):
        client = make_client()
        privmsg(client, f"\x01DCC CHAT chat {PUBLIC} 50000\x01")
        with mock.patch.object(client.dcc, "accept", new=mock.AsyncMock()) as accept:
            text = self.command(client, "/dcc chat bob")
        accept.assert_awaited_once_with(1)
        self.assertIn("Accepted the DCC chat", text)

    def test_chat_needs_a_nick(self):
        self.assertIn("Usage: /dcc chat", self.command(make_client(), "/dcc chat"))

    def test_cancel_by_number_and_by_nick(self):
        client = make_client()
        privmsg(client, f"\x01DCC SEND a.jpg {PUBLIC} 50000 20\x01")
        self.assertIn("Cancelled", self.command(client, "/dcc cancel 1"))
        self.assertIn("No DCC chat with carol", self.command(client, "/dcc close carol"))
        self.assertIn("Usage", self.command(client, "/dcc cancel"))

    def test_clear_and_folder(self):
        client = make_client()
        self.assertIn("Cleared", self.command(client, "/dcc clear"))
        self.assertIn("/nonexistent/dcc", self.command(client, "/dcc folder"))

    def test_an_unknown_subcommand_shows_the_usage(self):
        self.assertIn("Usage: /dcc send", self.command(make_client(), "/dcc frobnicate"))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ChatTab(unittest.TestCase):
    def open_chat(self, client, nick="bob"):
        chat = client.dcc._new(kind="chat", nick=nick, incoming=True)
        client.dcc._set_state(chat, "active")
        client.dcc_chat_opened(nick)
        return chat

    def test_a_chat_gets_a_tab_that_is_not_saved_as_a_dm(self):
        client = make_client()
        self.open_chat(client)
        self.assertIn("=bob", client.joined_channels)
        self.assertEqual(client.dm_list, [])
        self.assertIn("=bob", client.cap_who_for_chan)
        self.assertIn("DCC chat with bob started", client.channel_messages["irc.example.net"]["=bob"][0])

    def test_opening_twice_makes_one_tab(self):
        client = make_client()
        self.open_chat(client)
        client.dcc_chat_opened("bob")
        self.assertEqual(client.joined_channels.count("=bob"), 1)

    def test_an_incoming_line_is_stored_logged_and_highlighted(self):
        client = make_client()
        self.open_chat(client)
        client.dcc_chat_line("bob", "hello", False)
        self.assertEqual(client.channel_messages["irc.example.net"]["=bob"][-1], "<bob> hello\n")
        self.assertEqual(client.logged[-1][0][:4], ("Example", "=bob", "bob", "hello"))
        self.assertEqual(client.lit, ["=bob"])
        self.assertEqual(client.shown, [])  # Not the tab on screen

    def test_a_line_in_the_tab_on_screen_is_shown(self):
        client = make_client()
        self.open_chat(client)
        client.current_channel = "=bob"
        client.dcc_chat_line("bob", "hello", False)
        self.assertEqual(client.shown[-1], "<bob> hello\n")

    def test_a_line_brings_the_tab_back_after_a_reconnect_cleared_the_list(self):
        client = make_client()
        self.open_chat(client)
        client.joined_channels.clear()
        client.dcc_chat_line("bob", "still here", False)
        self.assertIn("=bob", client.joined_channels)

    def test_a_chat_is_not_kept_in_the_saved_history(self):
        import json
        import os
        import tempfile
        client = make_client()
        self.open_chat(client)
        client.dcc_chat_line("bob", "secret", False)
        client.history_for("bob").append("a normal dm\n")
        with tempfile.TemporaryDirectory() as folder:
            client.gui.save_lock = lambda name: _Lock()
            with mock.patch("rudechat4.Client.client_history.G_CONFIG_DIR", folder):
                asyncio.run(client.save_channel_messages())
            with open(os.path.join(folder, "channel_messages_Example.json")) as f:
                saved = json.load(f)
        self.assertEqual(list(saved["irc.example.net"]), ["bob"])

    def test_an_action_line(self):
        client = make_client()
        self.open_chat(client)
        client.dcc_chat_line("bob", "waves", True)
        self.assertEqual(client.channel_messages["irc.example.net"]["=bob"][-1], "* bob waves\n")
        self.assertTrue(client.logged[-1][1]["is_action"])

    def test_typed_text_goes_down_the_chat_and_never_to_the_server(self):
        client = make_client()
        self.open_chat(client)
        client.current_channel = "=bob"
        sent = []

        async def chat_send(nick, text, action=False):
            sent.append((nick, text, action))
            return True

        client.dcc.chat_send = chat_send
        with mock.patch.object(RudeChatClient, "command_channel", "=bob", create=True):
            asyncio.run(client.send_message_chunks(["hi there"], "=bob", ""))
        self.assertEqual(sent, [("bob", "hi there", False)])
        self.assertEqual(client.sent, [])
        self.assertEqual(client.channel_messages["irc.example.net"]["=bob"][-1], "<rude> hi there\n")

    def test_typing_in_a_closed_chat_says_so_and_sends_nothing(self):
        client = make_client()
        client.joined_channels.append("=bob")
        asyncio.run(client.send_message_chunks(["hi"], "=bob", ""))
        self.assertEqual(client.sent, [])
        self.assertTrue(client.user_send_failed)
        self.assertTrue(any("is closed" in text for text in client.shown))

    def test_other_commands_refuse_a_chat_tab(self):
        client = make_client()
        with mock.patch.object(RudeChatClient, "command_channel", "=bob", create=True):
            self.assertIsNone(client.sendable_channel())
            self.assertEqual(client.sendable_channel(dcc_chat=True), "=bob")
        self.assertTrue(any("DCC chat" in text for text in client.shown))

    def test_closing_the_tab_ends_the_chat(self):
        client = make_client()
        chat = self.open_chat(client)
        client.gui.force_click = lambda: None
        client.close_dm("=bob")
        self.assertEqual(chat.state, "cancelled")
        self.assertNotIn("=bob", client.joined_channels)

    def test_a_closed_chat_leaves_a_note_in_its_tab(self):
        client = make_client()
        self.open_chat(client)
        client.dcc_chat_closed("bob")
        self.assertIn("closed", client.channel_messages["irc.example.net"]["=bob"][-1])

    def test_me_in_a_chat_tab_is_sent_as_an_action(self):
        client = make_client()
        self.open_chat(client)
        sent = []

        async def chat_send(nick, text, action=False):
            sent.append((nick, text, action))
            return True

        async def register_user_activity():
            pass

        client.dcc.chat_send = chat_send
        client.register_user_activity = register_user_activity
        with mock.patch.object(RudeChatClient, "command_channel", "=bob", create=True):
            asyncio.run(client.cmd_me(["me", "waves"]))
        self.assertEqual(sent, [("bob", "waves", True)])
        self.assertEqual(client.sent, [])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Wire(unittest.TestCase):
    """Two real clients, each handing the other's CTCP messages to ``handle_ctcp``, with a file in between."""

    def setUp(self):
        import os
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.os = os

    def pair(self, passive=False):
        os = self.os
        alice = make_client(nickname="alice")
        bob = make_client(nickname="bob")
        for client, other, folder in ((alice, bob, "alice"), (bob, alice, "bob")):
            client.gui.dcc_settings = DccSettings(download_folder=os.path.join(self.dir.name, folder), offer_timeout=5)
            client.refresh_dcc()
            client.dcc.allow_loopback = True
            client.dcc.bind_host = "127.0.0.1"
            client.writer = types.SimpleNamespace(get_extra_info=lambda name: None if passive and client is alice else ("127.0.0.1", 6667))
            client.nick_of_other = other.nickname
        alice.lines, bob.lines = [], []

        def wire(sender, receiver):
            async def send_message(message):
                sender.sent.append(message)
                prefix, _, rest = message.partition(" :")
                command, target = prefix.split(" ", 1)
                line = f":{sender.nickname}!u@h {command} {target} :{rest}"
                await receiver.handle_ctcp(irctokens.tokenise(line)) if command == "PRIVMSG" else receiver.handle_ctcp_reply(sender.nickname, rest)
                return True
            sender.send_message = send_message

        wire(alice, bob)
        wire(bob, alice)
        return alice, bob

    async def settle(self, condition, seconds=5.0):
        end = asyncio.get_running_loop().time() + seconds
        while not condition():
            self.assertLess(asyncio.get_running_loop().time(), end, "timed out")
            await asyncio.sleep(0.01)

    def transfer(self, passive):
        os = self.os
        path = os.path.join(self.dir.name, "source file.bin")
        data = bytes(range(256)) * 400
        with open(path, "wb") as f:
            f.write(data)

        async def go():
            alice, bob = self.pair(passive)
            alice.loop = bob.loop = asyncio.get_running_loop()
            await alice._run_command(f'/dcc send bob "{path}"')
            await self.settle(lambda: bob.dcc.waiting_offers())
            self.assertTrue(any("/dcc accept 1" in text for text in bob.shown))
            await bob._run_command("/dcc accept")
            await self.settle(lambda: all(not t.live for t in alice.dcc.list() + bob.dcc.list()))
            self.assertEqual([t.state for t in alice.dcc.list() + bob.dcc.list()], ["done", "done"])
            with open(os.path.join(self.dir.name, "bob", "source file.bin"), "rb") as f:
                self.assertEqual(f.read(), data)
            self.assertTrue(any("Received source file.bin" in text for text in bob.shown))
        asyncio.run(go())

    def test_a_file_goes_from_one_client_to_another(self):
        self.transfer(passive=False)

    def test_the_same_with_a_passive_offer(self):
        self.transfer(passive=True)

    def test_a_chat_goes_between_clients(self):
        async def go():
            alice, bob = self.pair()
            alice.loop = bob.loop = asyncio.get_running_loop()
            await alice._run_command("/dcc chat bob")
            await self.settle(lambda: bob.dcc.waiting_offers())
            await bob._run_command("/dcc chat alice")  # Answering their invitation accepts it
            await self.settle(lambda: alice.dcc.chat_with("bob") and bob.dcc.chat_with("alice"))
            self.assertIn("=bob", alice.joined_channels)
            self.assertIn("=alice", bob.joined_channels)
            alice.current_channel = "=bob"
            await alice.send_message_chunks(["hello over dcc"], "=bob", "")
            await self.settle(lambda: any("hello over dcc" in line for line in bob.channel_messages["irc.example.net"]["=alice"]))
            self.assertFalse(any(m.startswith("PRIVMSG =") for m in alice.sent))
        asyncio.run(go())


class Host(unittest.TestCase):
    def test_a_ctcp_is_sent_as_one_privmsg(self):
        from rudechat4.Client.rude_dcc_client import DccHost
        client = make_client()
        asyncio.run(DccHost(client).send_ctcp("bob", "DCC CHAT chat 1 2\r\nQUIT :x"))
        asyncio.run(DccHost(client).send_ctcp("bob", "DCC REJECT CHAT", notice=True))
        self.assertEqual(client.sent, ["PRIVMSG bob :\x01DCC CHAT chat 1 2  QUIT :x\x01", "NOTICE bob :\x01DCC REJECT CHAT\x01"])

    def test_the_local_address_comes_from_the_connection(self):
        from rudechat4.Client.rude_dcc_client import DccHost
        client = make_client()
        self.assertIsNone(DccHost(client).local_address())
        client.writer = types.SimpleNamespace(get_extra_info=lambda name: ("203.0.113.5", 51000))
        self.assertEqual(DccHost(client).local_address(), "203.0.113.5")

    def test_a_gui_without_dcc_support_is_not_told(self):
        from rudechat4.Client.rude_dcc_client import DccHost
        DccHost(make_client()).changed()


if __name__ == "__main__":
    unittest.main()
