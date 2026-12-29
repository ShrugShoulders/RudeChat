"""Check that the ignore list covers notices and invites, not only messages. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient


def make_client(ignore=("spam!*@*",)):
    client = base_client()
    client.ignore_list = list(ignore)
    client.casemapping = "rfc1459"
    client.nickname = "rude"
    client.chantypes = ["#"]
    client.statusmsg = ""
    client.server = "irc.example.net"
    client.channel_messages = {}
    client.shown = []
    client.server_lines = []
    client.commands = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.add_server_message = lambda text, in_view=False: client.server_lines.append(text)
    client.add_notice_to_history = lambda channel, data: client.shown.append(("history", channel))
    client.gui.popped_out_channels = {}

    async def command_parser(text, pop_out=None):
        client.commands.append(text)
    client.command_parser = command_parser

    async def join_then_show(channel, key=None, switch=True):
        client.commands.append(f"/join {channel}")
    client.join_then_show = join_then_show
    return client


def notice(client, line):
    return client.prtcl_NOTICE(irctokens.tokenise(line))


def invite(client, line):
    return asyncio.run(client.prtcl_INVITE(irctokens.tokenise(line)))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class IgnoredNotices(unittest.TestCase):
    def test_a_notice_from_an_ignored_user_is_dropped(self):
        client = make_client()
        notice(client, ":spam!u@h NOTICE rude :buy stuff")
        self.assertEqual(client.shown, [])
        self.assertEqual(client.server_lines, [])

    def test_a_channel_notice_from_an_ignored_user_is_not_kept(self):
        client = make_client()
        notice(client, ":spam!u@h NOTICE #chan :buy stuff")
        self.assertEqual(client.shown, [])
        self.assertEqual(client.server_lines, [])

    def test_the_mask_is_matched_in_any_case(self):
        client = make_client()
        notice(client, ":SPAM!u@h NOTICE rude :buy stuff")
        self.assertEqual(client.shown, [])

    def test_a_notice_from_someone_else_is_shown(self):
        client = make_client()
        notice(client, ":bob!u@h NOTICE rude :hello")
        self.assertEqual(len(client.shown), 1)
        self.assertEqual(len(client.server_lines), 1)

    def test_a_notice_from_a_server_is_shown(self):
        client = make_client()
        notice(client, ":irc.example.net NOTICE rude :*** Looking up your hostname")
        self.assertEqual(len(client.shown), 1)

    def test_an_ignored_nickserv_still_reports_a_refused_password(self):
        client = make_client(ignore=("NickServ!*@*",))
        result = notice(client, ":NickServ!s@services NOTICE rude :Invalid password for rude")
        self.assertTrue(result)

    def test_nothing_ignored_changes_nothing(self):
        client = make_client(ignore=())
        notice(client, ":spam!u@h NOTICE rude :hi")
        self.assertEqual(len(client.shown), 1)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class IgnoredInvites(unittest.TestCase):
    def test_an_invite_from_an_ignored_user_does_not_join(self):
        client = make_client()
        client.auto_join_invite = True
        invite(client, ":spam!u@h INVITE rude #spamchan")
        self.assertEqual(client.commands, [])
        self.assertEqual(client.shown, [])

    def test_an_invite_from_an_ignored_user_is_not_announced(self):
        client = make_client()
        client.auto_join_invite = False
        invite(client, ":spam!u@h INVITE rude #spamchan")
        self.assertEqual(client.shown, [])

    def test_an_invite_from_someone_else_still_joins(self):
        client = make_client()
        client.auto_join_invite = True
        invite(client, ":bob!u@h INVITE rude #fun")
        self.assertEqual(client.commands, ["/join #fun"])

    def test_an_invite_from_someone_else_is_announced_without_auto_join(self):
        client = make_client()
        client.auto_join_invite = False
        invite(client, ":bob!u@h INVITE rude #fun")
        self.assertEqual(client.commands, [])
        self.assertEqual(len(client.shown), 1)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class IgnoredMessagesStillWork(unittest.TestCase):
    def test_a_private_message_from_an_ignored_user_is_still_dropped(self):
        client = make_client()
        called = []

        async def prepare(*args, **kwargs):
            called.append(args)
        client.prepare_direct_message = prepare
        stored = []
        client.store_ignored_message = stored.append   # Kept for unignoring, see test_ignored_messages
        asyncio.run(client.prtcl_PRIVMSG(irctokens.tokenise(":spam!u@h PRIVMSG rude :psst")))
        self.assertEqual(called, [])
        self.assertEqual(len(stored), 1)


if __name__ == "__main__":
    unittest.main()
