"""Check that /search -a keeps the newest matches overall. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import unittest

from rudechat4.Client.rude_ircutil import newest_matches


def lines(prefix, start, count, step=1):
    return [f"[10:{start + n * step:02d}:00] {prefix}{n}" for n in range(count)]


class NewestMatches(unittest.TestCase):
    def test_the_newest_come_from_every_channel_not_the_last_ones(self):
        early = lines("a", 0, 5)               # 10:00 to 10:04, a channel listed first
        late = lines("b", 10, 5)               # 10:10 to 10:14
        got = newest_matches([("#a", early), ("#b", late)], limit=3)
        self.assertEqual(got, ["#b: [10:12:00] b2", "#b: [10:13:00] b3", "#b: [10:14:00] b4"])
        got = newest_matches([("#b", late), ("#a", early)], limit=3)   # the order of channels does not matter
        self.assertEqual(got, ["#b: [10:12:00] b2", "#b: [10:13:00] b3", "#b: [10:14:00] b4"])

    def test_channels_are_interleaved_oldest_first(self):
        got = newest_matches([("#a", ["[10:00:00] x", "[10:04:00] z"]), ("#b", ["[10:02:00] y"])])
        self.assertEqual(got, ["#a: [10:00:00] x", "#b: [10:02:00] y", "#a: [10:04:00] z"])

    def test_a_time_going_backwards_is_midnight(self):
        night = ["[23:50:00] old", "[00:10:00] new"]
        day = ["[00:05:00] mid"]
        got = newest_matches([("#a", night), ("#b", day)], limit=2)
        self.assertEqual(got, ["#b: [00:05:00] mid", "#a: [00:10:00] new"])

    def test_a_line_without_a_time_follows_the_one_before(self):
        got = newest_matches([("#a", ["[10:00:00] one", "more of one", "[10:09:00] two"]), ("#b", ["[10:05:00] mid"])])
        self.assertEqual(got, ["#a: [10:00:00] one", "#a: more of one", "#b: [10:05:00] mid", "#a: [10:09:00] two"])

    def test_times_without_seconds_work(self):
        got = newest_matches([("#a", ["[10:00] one"]), ("#b", ["[09:59] zero"])])
        self.assertEqual(got, ["#b: [09:59] zero", "#a: [10:00] one"])

    def test_nothing_gives_nothing(self):
        self.assertEqual(newest_matches([]), [])
        self.assertEqual(newest_matches([("#a", [])]), [])


if __name__ == "__main__":
    unittest.main()
