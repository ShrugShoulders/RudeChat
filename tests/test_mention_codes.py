"""Formatting codes beside our nick don't hide a mention."""
import unittest

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class MentionBesideCodes(unittest.TestCase):
    def setUp(self):
        self.client = make_client(nickname="connor")

    def test_a_nick_straight_after_a_code_is_a_mention(self):
        for line in ("\x0304connor: hi", "\x034,12connor", "hi \x02\x0312connor\x0f", "\x1b[31mconnor\x1b[0m"):
            with self.subTest(line=line):
                self.assertTrue(self.client.is_it_a_mention(line))

    def test_a_longer_nick_is_still_not(self):
        for line in ("\x0304connor_: hi", "conn\x0304orx", "4connor"):
            with self.subTest(line=line):
                self.assertFalse(self.client.is_it_a_mention(line))


if __name__ == "__main__":
    unittest.main()
