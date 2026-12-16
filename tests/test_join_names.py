"""A channel name that holds whitespace is refused, and a name handed over by a caller is never re-split.

An invite to ``#decoy<NBSP>key`` used to be turned into the text ``/join #decoy<NBSP>key`` and parsed again.
``str.split`` breaks on every Unicode space, so the client joined ``#decoy`` with the key ``key``.
"""
import asyncio
import unittest

import irctokens

from test_join_channel import make_client, RudeChatClient

SPACES = ["\t", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x1f", "\x85", "\xa0", " ", " ", " ",
          " ", " ", " ", "　"]


def client_for_invite(**settings):
    client = make_client(**settings)
    client.nickname = "rude"
    client.cap_who_for_chan = []
    client.gui.highlight_who_channels = lambda: None
    client.gui.update_channel_label = lambda: None
    client.is_ignored = lambda tokens: False
    client.channel_line = lambda *a, **k: None
    client.is_valid_channel = RudeChatClient.is_valid_channel.__get__(client)

    async def send_who(target):
        client.sent.append(f"WHO {target}")
    client.send_who = send_who
    return client


def invite(client, channel):
    line = irctokens.tokenise(f":mallory!u@h INVITE rude :{channel}")
    asyncio.run(client.prtcl_INVITE(line))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class InviteWithSpaceInName(unittest.TestCase):
    def test_no_such_name_is_joined_or_split(self):
        for space in SPACES:
            with self.subTest(space=hex(ord(space))):
                client = client_for_invite(auto_join_invite=True)
                invite(client, f"#decoy{space}secretkey")
                self.assertEqual([c for c in client.sent if c.startswith("JOIN")], [])
                self.assertEqual(client.joined_channels, [])
                self.assertTrue(any("Not joining" in str(t) for t in client.shown))

    def test_the_odd_character_is_spelled_out_for_the_user(self):
        client = client_for_invite(auto_join_invite=True)
        invite(client, "#target\xa0x")
        self.assertTrue(any("#target\\xa0x" in str(t) for t in client.shown))

    def test_a_plain_invite_still_joins_and_asks_for_who(self):
        client = client_for_invite(auto_join_invite=True)
        invite(client, "#fun")
        self.assertEqual(client.sent, ["JOIN #fun", "WHO #fun"])

    def test_without_auto_join_a_plain_invite_is_only_announced(self):
        client = client_for_invite(auto_join_invite=False)
        invite(client, "#fun")
        self.assertEqual(client.sent, [])
        self.assertTrue(any("invited you to join #fun" in str(t) for t in client.shown))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class JoinChannelRefuses(unittest.TestCase):
    def join(self, channel, key=None):
        client = client_for_invite()
        return client, asyncio.run(client.join_channel(channel, key))

    def test_a_name_with_whitespace_or_a_control_character_is_refused(self):
        for bad in [f"#a{s}b" for s in SPACES] + ["#a\x00b", "#a\x07b", "#a\x7fb", "#a b", "#a\nb"]:
            with self.subTest(name=repr(bad)):
                client, sent = self.join(bad)
                self.assertFalse(sent)
                self.assertEqual(client.sent, [])

    def test_a_key_with_whitespace_is_refused(self):
        client, sent = self.join("#room", "two words")
        self.assertFalse(sent)
        self.assertEqual(client.sent, [])
        client, sent = self.join("#room", "key\xa0x")
        self.assertFalse(sent)

    def test_a_normal_name_and_key_still_join(self):
        client, sent = self.join("#room", "s3cret")
        self.assertTrue(sent)
        self.assertEqual(client.sent, ["JOIN #room s3cret"])

    def test_names_with_ordinary_unicode_letters_still_join(self):
        client, sent = self.join("#café-日本語")
        self.assertTrue(sent)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class CallersPassTheNameWhole(unittest.TestCase):
    def test_join_and_who_sends_the_name_as_one_word(self):
        client = client_for_invite()
        asyncio.run(client.join_and_who("#x"))
        self.assertEqual(client.sent, ["JOIN #x", "WHO #x"])

    def test_join_and_who_does_nothing_more_when_the_join_is_refused(self):
        client = client_for_invite()
        asyncio.run(client.join_and_who("#x\xa0y"))
        self.assertEqual(client.sent, [])

    def test_the_gui_click_handlers_do_not_go_through_the_command_parser(self):
        import inspect
        from rudechat4.GUI import rude_popout, list_window
        from rudechat4 import rude_gui
        for source in (inspect.getsource(rude_gui.RudeGui.join_clicked_channel),
                       inspect.getsource(rude_popout.RudePopout.join_clicked_channel),
                       inspect.getsource(list_window)):
            self.assertNotIn('command_parser(f"/join', source)
            self.assertNotIn("command_parser(f'/join", source)


if __name__ == "__main__":
    unittest.main()
