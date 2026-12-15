"""Check that a server's entry in the server list is found by its whole name, hyphens included.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import unittest

from test_capabilities import make_client, RudeChatClient


class FakeCombo:
    def __init__(self, *texts):
        self.texts = list(texts)
        self.data = {}

    def count(self):
        return len(self.texts)

    def itemText(self, index):
        return self.texts[index]

    def setItemData(self, index, value, role):
        self.data[(index, role)] = value


def make_highlight_client(server_name, *entries):
    client = make_client()
    client.server_name = server_name
    client.activity_note_color = "#008000"
    client.mention_note_color = "#ff0000"
    combo = FakeCombo(*entries)
    client.gui = type("Gui", (), {"server_selector_box": combo, "irc_client": None, "list_server_fg": "#000000",
                                  "server_colors": {}})()
    return client, combo


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ServerHighlight(unittest.TestCase):
    def test_a_name_with_a_hyphen_is_found(self):
        client, combo = make_highlight_client("my-net", "Libera", "my-net")
        client.highlight_server(server_activity=True)
        self.assertEqual(client.gui.server_colors, {1: {'fg': "#000000", 'bg': "#008000"}})

    def test_a_name_with_a_hyphen_is_found_with_a_ping_suffix(self):
        client, combo = make_highlight_client("my-net", "Libera - 20ms", "my-net - 23ms")
        client.highlight_server(server_activity=True)
        self.assertEqual(list(client.gui.server_colors), [1])

    def test_a_plain_name_with_a_ping_suffix_is_found(self):
        client, combo = make_highlight_client("Libera", "Libera - 20ms", "OFTC")
        client.highlight_server(server_activity=True)
        self.assertEqual(list(client.gui.server_colors), [0])

    def test_a_longer_name_that_starts_the_same_is_not_matched(self):
        client, combo = make_highlight_client("my", "my-net", "my - 5ms")
        client.highlight_server(server_activity=True)
        self.assertEqual(list(client.gui.server_colors), [1])

    def test_a_mention_uses_the_mention_colour(self):
        client, combo = make_highlight_client("my-net", "my-net")
        client.highlight_server(is_mention=True)
        self.assertEqual(client.gui.server_colors, {0: {'fg': "#000000", 'bg': "#ff0000"}})


if __name__ == "__main__":
    unittest.main()
