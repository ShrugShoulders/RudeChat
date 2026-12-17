"""Verbs ending -uses and -ases are spelled properly after "they"."""
import unittest

from rudechat4.Client.rude_pronouns import _conjugate


class SingleSStems(unittest.TestCase):
    def test_the_stem_loses_es_or_only_s(self):
        for verb, plural in (("focuses", "focus"), ("Refocuses", "Refocus"), ("buses", "bus"), ("biases", "bias"),
                             ("uses", "use"), ("causes", "cause"), ("refuses", "refuse"), ("teases", "tease")):
            with self.subTest(verb=verb):
                self.assertEqual(_conjugate(verb), plural)


if __name__ == "__main__":
    unittest.main()
