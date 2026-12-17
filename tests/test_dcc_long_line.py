"""A long DCC chat line is split between characters, never inside one."""
import asyncio
import types
import unittest
from unittest import mock

try:
    from rudechat4.Client import rude_dcc
except ImportError:  # Dependencies are missing
    rude_dcc = None


@unittest.skipIf(rude_dcc is None, "RudeChat cannot be imported")
class LongChatLine(unittest.TestCase):
    def test_every_piece_is_whole_text_within_the_limit(self):
        for text in ("a" * 399 + "é" * 5, "€" * 300, "ab" + "😀" * 250):
            written = []
            writer = types.SimpleNamespace(write=written.append, drain=mock.AsyncMock())
            session = types.SimpleNamespace(chat_with=lambda nick: types.SimpleNamespace(writer=writer))
            self.assertTrue(asyncio.run(rude_dcc.DccManager.chat_send(session, "bob", text)))
            pieces = [line[:-1].decode("utf-8") for line in written]  # Fails on a cut character
            self.assertEqual("".join(pieces), text)
            self.assertTrue(all(len(piece.encode()) <= rude_dcc.MAX_CHAT_LINE for piece in pieces))


if __name__ == "__main__":
    unittest.main()
