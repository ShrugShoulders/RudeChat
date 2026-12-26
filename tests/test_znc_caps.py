"""ZNC's self-message and playback capabilities."""
import asyncio
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

try:
    import irctokens
    from rudechat4.Client import client_history
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


def client(**settings):
    c = make_client(server_name="Net", server="irc.example", **settings)
    c.nickname = "connor"
    return c


def line(text):
    return irctokens.tokenise(text)


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class SelfMessage(unittest.TestCase):
    def echoed(self, caps, text):
        c = client()
        c.enabled_caps = set(caps)
        c.handle_echoed_privmsg = mock.AsyncMock()
        c.is_ignored = lambda tokens: True  # Anything not ours stops here
        c.store_ignored_message = lambda tokens: None
        asyncio.run(c.prtcl_PRIVMSG(line(text)))
        return c.handle_echoed_privmsg.await_count

    def test_another_clients_message_is_ours(self):
        self.assertEqual(self.echoed(["znc.in/self-message"], ":connor!u@h PRIVMSG bob :hi"), 1)
        self.assertEqual(self.echoed(["znc.in/self-message"], ":Connor!u@h PRIVMSG #a :hi"), 1)

    def test_without_the_capability_or_from_others_it_is_not(self):
        self.assertEqual(self.echoed([], ":connor!u@h PRIVMSG bob :hi"), 0)
        self.assertEqual(self.echoed(["znc.in/self-message"], ":bob!u@h PRIVMSG connor :hi"), 0)
        self.assertEqual(self.echoed(["znc.in/self-message"], ":connor!u@h PRIVMSG connor :note to self"), 0)


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class Playback(unittest.TestCase):
    def test_both_capabilities_are_asked_for_when_listed(self):
        c = client()
        c.server_caps = {"znc.in/playback": "", "znc.in/self-message": ""}
        c.enabled_caps, c.cap_requested = set(), set()
        self.assertEqual(set(c.cap_extras_wanted()), {"znc.in/playback", "znc.in/self-message"})

    def test_the_request_starts_just_after_the_newest_line(self):
        c = client()
        c.enabled_caps = {"znc.in/playback"}
        for stamp in ("2026-01-01T00:00:10.500Z", "2026-01-01T00:00:05.000Z"):
            c.note_playback_time(line(f"@time={stamp} :bob!u@h PRIVMSG #a :x"))
        newest = c.playback_since
        c.send_message = mock.AsyncMock()
        for c.playback_from, wanted in ((0, "0"), (newest, f"{newest + 0.001:.3f}")):
            asyncio.run(c.request_playback())
            c.send_message.assert_awaited_with(f"PRIVMSG *playback :Play * {wanted}")
        self.assertEqual(newest % 60, 10.5)

    def test_nothing_is_asked_of_a_server_without_it(self):
        c = client()
        c.enabled_caps, c.send_message = set(), mock.AsyncMock()
        asyncio.run(c.request_playback())
        c.send_message.assert_not_awaited()

    def test_the_time_is_saved_with_the_history_and_read_back(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        with mock.patch.object(client_history, "G_CONFIG_DIR", folder):
            c = client()
            lock = asyncio.Lock()
            c.gui = types.SimpleNamespace(save_lock=lambda name: lock)
            c.channel_messages, c.moved_hosts, c.playback_since = {}, set(), 1234.5
            asyncio.run(c.save_channel_messages())
            again = client()
            again.load_playback_time()
        self.assertEqual(again.playback_since, 1234.5)


if __name__ == "__main__":
    unittest.main()
