"""Check the QUIT reason and the message shown when a read fails. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest
from unittest import mock

from test_capabilities import make_client, RudeChatClient

reason = RudeChatClient.disconnect_reason if RudeChatClient else None


class Reason(unittest.TestCase):
    def test_a_timeout_names_the_wait(self):
        self.assertEqual(reason(asyncio.TimeoutError(), 256), "Read timeout (256 seconds)")

    def test_a_connection_error_with_no_text_names_its_type(self):
        self.assertEqual(reason(ConnectionResetError()), "ConnectionResetError")
        self.assertEqual(reason(ConnectionError("No active connection")), "No active connection")

    def test_an_os_error_uses_its_system_message(self):
        self.assertEqual(reason(OSError(54, "Connection reset by peer")), "Connection reset by peer")

    def test_none_is_never_the_reason(self):
        self.assertNotIn("None", reason(OSError(None, None)))

    def test_a_timeout_without_a_wait_uses_its_type(self):
        self.assertEqual(reason(asyncio.TimeoutError()), "TimeoutError")

    def test_a_reason_is_one_short_line(self):
        out = reason(OSError(1, "bad\r\nQUIT :x   " + "y" * 500))
        self.assertNotIn("\n", out)
        self.assertNotIn("\r", out)
        self.assertLessEqual(len(out), 200)


class Raises:
    def __init__(self, client, error):
        self.client, self.error = client, error

    async def read(self, size):
        self.client.loop_running = False
        raise self.error


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ReceiveLoop(unittest.TestCase):
    def fail_with(self, error):
        client = make_client(loop_running=True, use_colors=True, _rx_leftover="", reader=None)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.reader = Raises(client, error)

        async def no_reconnect(config_file):
            pass

        client.reconnect = no_reconnect
        with mock.patch("rudechat4.rude_client.asyncio.wait_for", lambda coro, timeout: coro):
            asyncio.run(client.handle_incoming_message("unused.rudeserver"))
        return client

    def test_a_timeout_quits_with_a_reason_and_says_why(self):
        client = self.fail_with(asyncio.TimeoutError())
        self.assertEqual(client.sent, ["QUIT :Read timeout (256 seconds)"])
        self.assertEqual(client.shown, ["Disconnected: Read timeout (256 seconds)\n"])

    def test_a_connection_error_quits_with_a_reason_and_says_why(self):
        client = self.fail_with(ConnectionResetError())
        self.assertEqual(client.sent, ["QUIT :ConnectionResetError"])
        self.assertEqual(client.shown, ["Disconnected: ConnectionResetError\n"])

    def test_an_os_error_with_a_message_keeps_it(self):
        client = self.fail_with(OSError(54, "Connection reset by peer"))
        self.assertEqual(client.sent, ["QUIT :Connection reset by peer"])

    def test_no_quit_says_none(self):
        for error in (asyncio.TimeoutError(), ConnectionError(), OSError()):
            client = self.fail_with(error)
            self.assertFalse(any("None" in line for line in client.sent + client.shown), error)


class Chunks:
    """A reader that hands out chunks, then an error or an empty read (a closed socket), and stops the loop."""
    def __init__(self, client, items):
        self.client, self.items = client, list(items)

    async def read(self, size):
        item = self.items.pop(0)
        if not self.items:
            self.client.loop_running = False
        if isinstance(item, BaseException):
            raise item
        return item


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class BufferAfterReconnect(unittest.TestCase):
    def run_loop(self, ending):
        """Half a line, then ``ending`` (a failed read), a reconnect, and a whole line on the new connection."""
        client = make_client(loop_running=True, use_colors=True, _rx_leftover="", reader=None)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.received = []

        async def privmsg(tokens, znc_privmsg=False):
            client.received.append(tokens)

        client.prtcl_PRIVMSG = privmsg
        client.reader = Chunks(client, [b":old!u@h PRIVMSG #chan :half a li", ending])

        reconnects = []

        async def reconnect(config_file):
            reconnects.append(1)
            if len(reconnects) == 1:
                client.reader = Chunks(client, [b":new!u@h PRIVMSG #chan :a whole line\r\n", ConnectionResetError()])
                client.loop_running = True
            else:
                client.loop_running = False

        client.reconnect = reconnect
        with mock.patch("rudechat4.rude_client.asyncio.wait_for", lambda coro, timeout: coro):
            asyncio.run(client.handle_incoming_message("unused.rudeserver"))
        return client

    def check(self, ending):
        client = self.run_loop(ending)
        self.assertEqual([(t.hostmask.nickname, t.params[1]) for t in client.received], [("new", "a whole line")])

    def test_after_a_timeout(self):
        self.check(asyncio.TimeoutError())

    def test_after_an_os_error(self):
        self.check(OSError(54, "Connection reset by peer"))

    def test_after_a_closed_socket(self):
        self.check(b"")

    def test_a_line_split_across_reads_on_one_connection_still_joins(self):
        client = make_client(loop_running=True, use_colors=True, _rx_leftover="", reader=None)
        client.shown, client.received = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)

        async def privmsg(tokens, znc_privmsg=False):
            client.received.append(tokens)

        client.prtcl_PRIVMSG = privmsg
        client.reader = Chunks(client, [b":a!u@h PRIVMSG #chan :one ", b"line\r\n", ConnectionResetError()])

        async def reconnect(config_file):
            client.loop_running = False

        client.reconnect = reconnect
        with mock.patch("rudechat4.rude_client.asyncio.wait_for", lambda coro, timeout: coro):
            asyncio.run(client.handle_incoming_message("unused.rudeserver"))
        self.assertEqual([t.params[1] for t in client.received], ["one line"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class SplitCharacters(unittest.TestCase):
    """A UTF-8 character can be cut by the end of a read. It must arrive whole."""

    def receive(self, chunks):
        client = make_client(loop_running=True, use_colors=True, _rx_leftover="", reader=None)
        client.shown, client.received = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)

        async def privmsg(tokens, znc_privmsg=False):
            client.received.append(tokens.params[1])

        client.prtcl_PRIVMSG = privmsg
        client.reader = Chunks(client, list(chunks) + [ConnectionResetError()])

        async def reconnect(config_file):
            client.loop_running = False

        client.reconnect = reconnect
        with mock.patch("rudechat4.rude_client.asyncio.wait_for", lambda coro, timeout: coro):
            asyncio.run(client.handle_incoming_message("unused.rudeserver"))
        return client

    LINE = ":a!u@h PRIVMSG #chan :caf\u00e9 \u20ac \U0001F600 end\r\n".encode()

    def test_every_cut_point_of_a_line_gives_the_whole_text(self):
        for cut in range(1, len(self.LINE)):
            client = self.receive([self.LINE[:cut], self.LINE[cut:]])
            self.assertEqual(client.received, ["caf\u00e9 \u20ac \U0001F600 end"], cut)

    def test_a_line_cut_into_single_bytes(self):
        client = self.receive([bytes([b]) for b in self.LINE])
        self.assertEqual(client.received, ["caf\u00e9 \u20ac \U0001F600 end"])

    def test_bytes_that_are_not_utf8_are_read_as_windows_1252(self):
        client = self.receive([b":a!u@h PRIVMSG #chan :a\xffb\r\n"])
        self.assertEqual(client.received, ["a\u00ffb"])

    def test_half_a_character_from_an_old_connection_does_not_join_the_new_one(self):
        client = make_client()
        client.decode_received("\u00e9".encode()[:1])
        client.cap_reset()  # A new connection starts here
        self.assertEqual(client.decode_received(b"\xa9x"), "\u00a9x")  # Not the old half's \u00e9

    def test_decoding_works_on_a_client_that_never_reset(self):
        client = make_client()
        del client.rx_decoder
        self.assertEqual(client.decode_received("\u00e9".encode()), "\u00e9")

    def test_the_welcome_loop_and_the_main_loop_share_one_connection_decoder(self):
        client = make_client()
        part = "\u20ac".encode()
        self.assertEqual(client.decode_received(b"a" + part[:2]), "a")
        self.assertEqual(client.decode_received(part[2:] + b"b"), "\u20acb")

    def test_the_run_from_the_report_keeps_every_character(self):
        text = "x" + "\u00e9" * 2049  # The extra letter makes a read end inside a character
        raw = (":a!u@h PRIVMSG #chan :" + text + "\r\n").encode()
        client = self.receive([raw[i:i + 4096] for i in range(0, len(raw), 4096)])
        self.assertEqual(client.received, [text])


if __name__ == "__main__":
    unittest.main()
