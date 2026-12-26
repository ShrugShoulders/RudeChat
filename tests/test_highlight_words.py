"""Your own alert words count as a mention, as your nickname does."""
import asyncio
import unittest

from test_capabilities import make_client, RudeChatClient


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class HighlightWords(unittest.TestCase):
    def client(self, words):
        return make_client(nickname="Me", highlight_words=words)

    def test_a_word_or_phrase_is_a_mention_whatever_its_capitals(self):
        client = self.client("python, release day,c++")
        for text in ("I love Python!", "it's Release Day", "\x0304python\x0f", "c++ again", "hi Me"):
            self.assertTrue(client.is_it_a_mention(text), text)

    def test_part_of_a_word_is_not(self):
        client = self.client("cat")
        self.assertFalse(client.is_it_a_mention("concatenate the cats"))

    def test_no_words_leaves_only_the_nickname(self):
        for words in ("", " , ,"):
            client = self.client(words)
            self.assertFalse(client.is_it_a_mention("anything at all"))
            self.assertTrue(client.is_it_a_mention("me: hello"))

    def test_your_own_line_is_never_recorded(self):
        client = self.client("python")
        client.mentions = {}
        asyncio.run(client.notify_user_if_mentioned("python", "#a", "Me", "[00:00:00]"))
        self.assertEqual(client.mentions, {})


if __name__ == "__main__":
    unittest.main()
