"""Check that every line typed is cut to fit the 512 bytes a server relays. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

from rudechat4.Client import rude_ircutil as u
from test_capabilities import make_client, RudeChatClient


class SplitByBytes(unittest.TestCase):
    def test_short_text_is_one_piece(self):
        self.assertEqual(u.split_by_bytes("hello", 400), ["hello"])

    def test_every_piece_fits(self):
        for text in ("a" * 2000, "é" * 420, "😀" * 300, "word " * 400, "é" + "a" * 1000):
            for piece in u.split_by_bytes(text, 400):
                self.assertLessEqual(len(piece.encode()), 400)

    def test_nothing_is_lost_when_cut_inside_a_word(self):
        for text in ("a" * 2000, "é" * 420, "😀" * 300, "日本語" * 200):
            self.assertEqual("".join(u.split_by_bytes(text, 400)), text)

    def test_a_character_is_never_split(self):
        for piece in u.split_by_bytes("é" * 420, 401):
            piece.encode().decode("utf-8")  # Raises if cut inside a character.
            self.assertEqual(set(piece), {"é"})

    def test_words_stay_whole(self):
        text = " ".join(["word"] * 200)
        pieces = u.split_by_bytes(text, 100)
        self.assertTrue(all(set(p.split(" ")) == {"word"} for p in pieces))
        self.assertEqual(" ".join(pieces), text)

    def test_a_space_too_early_does_not_make_a_tiny_piece(self):
        pieces = u.split_by_bytes("ab " + "c" * 300, 100)
        self.assertEqual([len(p) for p in pieces], [100, 100, 100, 3])

    def test_exactly_the_limit_is_one_piece(self):
        self.assertEqual(len(u.split_by_bytes("a" * 400, 400)), 1)
        self.assertEqual(len(u.split_by_bytes("a" * 401, 400)), 2)

    def test_empty_text_gives_no_pieces(self):
        self.assertEqual(u.split_by_bytes("", 400), [])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Typing(unittest.TestCase):
    def client(self, **settings):
        client = make_client(nickname="rude", replace_pronouns=False, use_emojis=False, **settings)
        client.chunks = []
        client.sendable_channel = lambda dcc_chat=False: "#chan"

        async def register_user_activity():
            pass

        async def send_message_chunks(chunks, channel, timestamp):
            client.chunks.extend(chunks)

        client.register_user_activity = register_user_activity
        client.send_message_chunks = send_message_chunks
        return client

    def type_text(self, client, text):
        asyncio.run(client.handle_user_input(text, "[12:00:00] "))
        return client.chunks

    def test_a_short_first_line_then_a_long_line_is_cut(self):
        chunks = self.type_text(self.client(), "short\n" + "x" * 2000)
        self.assertEqual(chunks[0], "short")
        self.assertGreater(len(chunks), 2)
        self.assertEqual("".join(chunks[1:]), "x" * 2000)

    def test_accented_text_is_cut_by_bytes(self):
        client = self.client()
        chunks = self.type_text(client, "é" * 420)
        self.assertGreater(len(chunks), 1)
        self.assertEqual("".join(chunks), "é" * 420)

    def test_every_line_that_goes_out_fits_in_512_bytes_with_the_prefix(self):
        client = self.client()
        client.who_user_data = {"rude": {"username": "u" * 10, "host": "h" * 63}}
        for text in ("é" * 800, "x" * 3000 + "\n" + "😀" * 400, "word " * 500):
            client.chunks.clear()
            for chunk in self.type_text(client, text):
                line = f":rude!{'u' * 10}@{'h' * 63} PRIVMSG #chan :\x0303{chunk}\x0F\r\n"
                self.assertLessEqual(len(line.encode()), 512, text[:10])

    def test_a_long_channel_name_leaves_less_room(self):
        client = self.client()
        self.assertLess(client.text_byte_limit("#" + "c" * 50), client.text_byte_limit("#c"))

    def test_our_own_hostmask_is_used_when_known(self):
        client = self.client()
        guess = client.text_byte_limit("#chan")
        client.user_hostmasks = {"rude": ("me", "short.host")}
        client.user_realnames = {}
        self.assertGreater(client.text_byte_limit("#chan"), guess)

    def test_one_short_line_is_one_chunk(self):
        self.assertEqual(self.type_text(self.client(), "hello"), ["hello"])

    def test_each_pasted_line_is_its_own_chunk(self):
        self.assertEqual(self.type_text(self.client(), "one\ntwo\n\nthree"), ["one", "two", "three"])

    def test_only_blank_lines_send_nothing(self):
        self.assertEqual(self.type_text(self.client(), "\n\n"), [])

    def test_emoji_aliases_that_grow_are_counted(self):
        client = self.client()
        client.replace_emojis = lambda text: text.replace(":)", "😀")
        for chunk in self.type_text(client, ":) " * 600):
            self.assertLessEqual(len(chunk.encode()), client.text_byte_limit("#chan"))


if __name__ == "__main__":
    unittest.main()
