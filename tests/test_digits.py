"""Text with digits that aren't 0 to 9 must be refused like any other non-number, not crash int()."""
import unittest

from rudechat4.Util.digits import is_digits
from rudechat4.Util.format_codes import color_number
from rudechat4.Client import rude_ircv3


class Digits(unittest.TestCase):
    def test_only_ascii_digits_count(self):
        self.assertTrue(is_digits("0123456789"))
        for text in ("", " ", "12a", "\u00b2", "\u0663", "\uff11", "1\u00b2", "-1", "1.5"):
            self.assertFalse(is_digits(text), repr(text))

    def test_a_colour_number_with_odd_digits_is_not_a_number(self):
        self.assertEqual(color_number("4"), "04")
        self.assertIsNone(color_number("\u00b2"))
        self.assertIsNone(color_number("\u0664"))

    def test_an_sts_policy_with_odd_digits_is_read_without_error(self):
        policy = rude_ircv3.parse_sts("port=\u00b2,duration=\u0663")
        self.assertEqual((policy["port"], policy["duration"]), (None, None))
        policy = rude_ircv3.parse_sts("port=6697,duration=300")
        self.assertEqual((policy["port"], policy["duration"]), (6697, 300))


if __name__ == "__main__":
    unittest.main()
