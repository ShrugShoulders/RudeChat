"""Pronoun rewriting keeps capitalisation and gets verb endings right."""
import unittest

from rudechat4.Client.rude_pronouns import _neutralize, replace_pronouns


class Nouns(unittest.TestCase):
    def test_each_word_keeps_its_case(self):
        self.assertEqual(_neutralize("His Wife is here"), "Their Spouse is here")
        self.assertEqual(_neutralize("HIS WIFE"), "THEIR SPOUSE")
        self.assertEqual(_neutralize("his wife"), "their spouse")
        self.assertEqual(_neutralize("Her husband"), "Their spouse")
        self.assertEqual(_neutralize("her Husband"), "their Spouse")

    def test_the_gap_is_kept(self):
        self.assertEqual(_neutralize("his  son"), "their  child")


class Verbs(unittest.TestCase):
    def check(self, pairs):
        for before, after in pairs.items():
            self.assertEqual(_neutralize(before), after, before)

    def test_short_ie_verbs_keep_the_e(self):
        self.check({"he dies": "they die", "she lies": "they lie", "he ties it": "they tie it",
                    "He Dies": "They Die"})

    def test_ies_verbs_become_y(self):
        self.check({"he tries": "they try", "she flies": "they fly", "he carries it": "they carry it",
                    "She Tries": "They Try"})

    def test_ze_verbs_lose_only_the_s(self):
        self.check({"he sizes it": "they size it", "she freezes": "they freeze",
                    "she realizes it": "they realize it"})

    def test_es_endings_that_belong_to_the_stem(self):
        self.check({"he pushes": "they push", "he watches": "they watch", "she mixes": "they mix",
                    "he passes": "they pass", "he echoes": "they echo", "he buzzes": "they buzz",
                    "he aches": "they ache", "he uses": "they use"})

    def test_irregular_verbs(self):
        self.check({"he goes": "they go", "he does": "they do", "she has it": "they have it",
                    "he is": "they are"})

    def test_adverbs_ending_in_s_are_left_alone(self):
        self.assertEqual(_neutralize("he afterwards left"), "they afterwards left")


class Channels(unittest.TestCase):
    def test_only_listed_channels_change(self):
        self.assertEqual(replace_pronouns("His Wife dies", "#a", ["#A"]), "Their Spouse dies")
        self.assertEqual(replace_pronouns("His Wife dies", "#b", ["#A"]), "His Wife dies")

    def test_urls_are_not_touched(self):
        self.assertEqual(replace_pronouns("he dies http://x.y/his/wife", "#a", ["#a"]), "they die http://x.y/his/wife")


if __name__ == "__main__":
    unittest.main()
