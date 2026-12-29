import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Client import rude_ircutil as u
from test_capabilities import make_client, RudeChatClient


class SplitLine(unittest.TestCase):
    def test_crlf_ends_a_line(self):
        self.assertEqual(u.split_line("PING :a\r\nPONG"), ("PING :a", "PONG"))

    def test_a_bare_lf_ends_a_line(self):
        self.assertEqual(u.split_line("PING :a\nPONG"), ("PING :a", "PONG"))

    def test_no_line_break_means_no_line(self):
        self.assertIsNone(u.split_line("PING :a"))
        self.assertIsNone(u.split_line("PING :a\r"))

    def test_a_cr_inside_a_line_is_kept(self):
        self.assertEqual(u.split_line("a\rb\r\nrest"), ("a\rb", "rest"))

    def test_a_blank_line_comes_back_empty(self):
        self.assertEqual(u.split_line("\r\nrest"), ("", "rest"))

    def test_every_line_is_taken_in_turn(self):
        buffer, lines = "a\nb\r\nc\npartial", []
        while (taken := u.split_line(buffer)) is not None:
            line, buffer = taken
            lines.append(line)
        self.assertEqual((lines, buffer), (["a", "b", "c"], "partial"))


class RunawayBuffer(unittest.TestCase):
    def test_a_normal_buffer_is_kept(self):
        self.assertEqual(u.drop_runaway("x" * 1000), "x" * 1000)

    def test_a_long_run_with_no_line_break_is_dropped(self):
        self.assertEqual(u.drop_runaway("x" * (u.MAX_UNTERMINATED_CHARS + 1)), "")

    def test_many_complete_lines_are_kept(self):
        many = "line\n" * (u.MAX_UNTERMINATED_CHARS // 4)
        self.assertEqual(u.drop_runaway(many), many)


class FakeReader:
    def __init__(self, client, chunks):
        self.client = client
        self.chunks = list(chunks)

    async def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        self.client.loop_running = False
        raise asyncio.CancelledError


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ReceiveLoop(unittest.TestCase):
    def receive(self, chunks, use_colors=True):
        client = make_client(loop_running=True, use_colors=use_colors, _rx_leftover="", reader=None)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.add_server_message = lambda text, in_view=False: client.shown.append(text)
        client.reader = FakeReader(client, chunks)
        asyncio.run(client.handle_incoming_message("unused.rudeserver"))
        return client

    def test_colour_codes_are_stripped_even_when_a_read_ends_inside_one(self):
        # The \x03 ends one read and its digits start the next. They must not be left in the text.
        for chunks in ([b"PING :\x0304red\r\n"], [b"PING :\x03", b"04red\r\n"], [b"PING :\x0304,", b"05red\r\n"],
                       [b"PING :\x03", b"\r\n"]):
            client = self.receive(chunks, use_colors=False)
            self.assertEqual(client.sent, ["PONG :" if chunks[-1] == b"\r\n" else "PONG red"], chunks)

    def test_colour_codes_are_kept_when_colours_are_on(self):
        client = self.receive([b"PING :\x0304red\r\n"])
        self.assertEqual(client.sent, ["PONG \x0304red"])

    def test_crlf_lines_are_processed(self):
        client = self.receive([b"PING :one\r\nPING :two\r\n"])
        self.assertEqual(client.sent, ["PONG one", "PONG two"])

    def test_bare_lf_lines_are_processed(self):
        client = self.receive([b"PING :one\nPING :two\n"])
        self.assertEqual(client.sent, ["PONG one", "PONG two"])

    def test_a_line_split_across_reads_is_joined(self):
        client = self.receive([b"PING :on", b"e\r", b"\nPING :two\n"])
        self.assertEqual(client.sent, ["PONG one", "PONG two"])

    def test_a_runaway_stream_is_dropped_and_the_next_line_still_works(self):
        junk = b"x" * (u.MAX_UNTERMINATED_CHARS + 10)
        client = self.receive([junk, b"PING :after\n"])
        self.assertEqual(client.sent, ["PONG after"])
        self.assertTrue(any("no line break" in text for text in client.shown))


if __name__ == "__main__":
    unittest.main()
