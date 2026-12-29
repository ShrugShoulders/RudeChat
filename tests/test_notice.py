import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import irctokens

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_capabilities import make_client, RudeChatClient


def plain(text):
    """``text`` without its colour codes."""
    return re.sub("\x1b\\[[0-9;]*m|\x03\\d{0,2}|\x0f", "", text)


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Notices(unittest.TestCase):
    def client(self, popped_out=()):
        client = make_client(server="irc.example.net", chantypes=["#"])
        client.statusmsg = "@+"  # Set here because make_client resets the ISUPPORT values
        client.server_name = "Example"
        client.channel_messages = {"irc.example.net": {"#a": ["old a\n"], "#b": ["old b\n"], "bob": ["old bob\n"]}}
        client.shown = []
        client.server_lines = []
        client.piped = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.add_server_message = lambda text, in_view=False: client.server_lines.append(text)
        client.pipe_mode_to_pop_out = lambda data, channel: client.piped.append((data, channel))
        client.gui = SimpleNamespace(popped_out_channels={"Example": list(popped_out)} if popped_out else {})
        return client

    def notice(self, client, line):
        return client.prtcl_NOTICE(irctokens.tokenise(line))

    def test_a_channel_notice_is_shown_once(self):
        client = self.client()
        self.notice(client, ":ChanServ!s@services NOTICE #a :[#a] Welcome")
        self.assertEqual(len(client.shown), 1)
        self.assertIn("[#a] Welcome", client.shown[0])
        self.assertEqual(len(client.server_lines), 1)

    def test_a_channel_notice_is_saved_only_under_that_channel(self):
        client = self.client()
        self.notice(client, ":ChanServ!s@services NOTICE #a :[#a] Welcome")
        history = client.channel_messages["irc.example.net"]
        self.assertEqual(len(history["#a"]), 2)
        self.assertEqual(history["#b"], ["old b\n"])
        self.assertEqual(history["bob"], ["old bob\n"])

    def test_a_status_prefix_is_dropped_for_the_history(self):
        client = self.client()
        self.notice(client, ":ChanServ!s@services NOTICE @#a :ops only")
        history = client.channel_messages["irc.example.net"]
        self.assertEqual(len(history["#a"]), 2)
        self.assertNotIn("@#a", history)

    def test_a_notice_for_a_channel_we_are_not_in_makes_no_history(self):
        client = self.client()
        self.notice(client, ":ChanServ!s@services NOTICE #elsewhere :hello")
        self.assertNotIn("#elsewhere", client.channel_messages["irc.example.net"])
        self.assertEqual(len(client.shown), 1)

    def test_a_popped_out_channel_notice_goes_to_its_window_only(self):
        client = self.client(popped_out=["#a"])
        self.notice(client, ":ChanServ!s@services NOTICE #a :[#a] Welcome")
        self.assertEqual(client.shown, [])
        self.assertEqual(len(client.piped), 1)
        self.assertEqual(client.piped[0][1], "#a")
        self.assertEqual(len(client.server_lines), 1)

    def test_a_notice_for_a_channel_that_is_not_popped_out_is_shown_in_the_window(self):
        client = self.client(popped_out=["#b"])
        self.notice(client, ":ChanServ!s@services NOTICE #a :hello")
        self.assertEqual(len(client.shown), 1)
        self.assertEqual(client.piped, [])

    def test_a_private_notice_is_shown_once_and_not_saved_in_any_history(self):
        client = self.client()
        before = {k: list(v) for k, v in client.channel_messages["irc.example.net"].items()}
        self.notice(client, ":NickServ!s@services NOTICE rude :You are now identified")
        self.assertEqual(len(client.shown), 1)
        self.assertEqual(client.channel_messages["irc.example.net"], before)

    def test_a_wrong_password_notice_still_returns_true(self):
        client = self.client()
        self.assertTrue(self.notice(client, ":NickServ!s@services NOTICE rude :Invalid password for rude"))
        self.assertEqual(len(client.shown), 1)

    def test_a_notice_names_only_the_sender(self):
        client = self.client()
        self.notice(client, ":ChanServ!ChanServ@services.libera.chat NOTICE rude :***** ChanServ Help *****")
        self.assertEqual(plain(client.shown[0]), "-ChanServ- ***** ChanServ Help *****\n")
        self.assertEqual(client.server_lines, client.shown)

    def test_a_server_notice_names_the_server(self):
        client = self.client()
        self.notice(client, ":irc.example.net NOTICE * :*** Looking up your hostname")
        self.assertEqual(plain(client.shown[0]), "-irc.example.net- *** Looking up your hostname\n")

    def test_the_channel_is_named_only_outside_that_channel(self):
        client = self.client()
        client.current_channel = "#b"
        self.notice(client, ":ChanServ!s@services NOTICE @#a :ops only")
        self.assertEqual(plain(client.shown[0]), "-ChanServ:@#a- ops only\n")
        self.assertEqual(plain(client.server_lines[0]), "-ChanServ:@#a- ops only\n")
        self.assertEqual(plain(client.channel_messages["irc.example.net"]["#a"][-1]), "-ChanServ- ops only\n")
        client.current_channel = "#A"
        self.notice(client, ":ChanServ!s@services NOTICE #a :again")
        self.assertEqual(plain(client.shown[1]), "-ChanServ- again\n")


if __name__ == "__main__":
    unittest.main()
