"""/cq closes the open chat whatever capitals are typed."""
import unittest

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class ClosingByName(unittest.TestCase):
    def test_other_capitals_find_the_chat(self):
        client = make_client(joined_channels=["#a", "bob"], dm_list=["bob"])
        closed, shown = [], []
        client.close_dm = closed.append
        client.show_text = lambda message, store=True: shown.append(message)
        client.cmd_cq(["/cq", "BOB"])
        client.cmd_cq(["/cq", "carol"])
        self.assertEqual(closed, ["bob"])
        self.assertEqual(shown, ["No open private message with carol.\n"])


if __name__ == "__main__":
    unittest.main()
