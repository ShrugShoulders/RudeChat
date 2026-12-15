import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import irctokens
from test_capabilities import make_client, RudeChatClient


def batch_client():
    client = make_client()
    client.shown, client.pipes = [], []
    client.server = "example.net"
    client.channel_messages = {}
    client.current_channel = "#x"
    client.show_join_part_quit_nick = True
    client.show_full_hostmask = False
    client.use_time_stamp = False
    client.gui.irc_client = client
    client.gui.popped_out_channels = {"Example": []}
    client.gui.nickname_colors = {}
    client.friends = type("F", (), {"friend_online": lambda *a: None, "is_online": lambda *a: False,
                                    "mark_offline": lambda *a: None, "mark_online": lambda *a: None})()
    client.ansi_color_nickname = lambda nick: nick
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.pipe_mode_to_pop_out = lambda text, channel: client.pipes.append((channel, text))
    client.update_user_selector_list = lambda channel: None
    client.update_nickname_colors = lambda *a, **k: None
    client.note_hostmask = lambda *a: None
    client.sort_users = lambda users, channel: users
    client.channel_users = {"#x": ["alice", "bob", "carol"], "#y": ["alice"]}
    client.away_users_dict = {}
    client.dm_list = []
    return client


def feed(client, *lines):
    for line in lines:
        tokens = irctokens.tokenise(line)
        {"BATCH": client.prtcl_BATCH, "QUIT": client.prtcl_QUIT, "JOIN": client.prtcl_JOIN}[tokens.command](tokens)


class Table(unittest.TestCase):
    def test_batch_is_requested(self):
        self.assertIn("batch", RudeChatClient.CAP_EXTRAS)

    def test_a_batch_is_kept_while_open_and_dropped_when_closed(self):
        client = batch_client()
        feed(client, "BATCH +ab netsplit a.net b.net")
        self.assertEqual(client.batches["ab"]["type"], "netsplit")
        self.assertEqual(client.batches["ab"]["params"], ["a.net", "b.net"])
        feed(client, "BATCH -ab")
        self.assertEqual(client.batches, {})

    def test_closing_an_unknown_batch_does_nothing(self):
        client = batch_client()
        feed(client, "BATCH -zz", "BATCH", "BATCH +")
        self.assertEqual(client.batches, {})

    def test_the_table_has_a_limit(self):
        client = batch_client()
        for number in range(RudeChatClient.MAX_OPEN_BATCHES + 10):
            feed(client, f"BATCH +r{number} netsplit a b")
        self.assertEqual(len(client.batches), RudeChatClient.MAX_OPEN_BATCHES)
        self.assertNotIn("r0", client.batches)

    def test_an_old_batch_is_dropped_when_another_opens(self):
        client = batch_client()
        feed(client, "BATCH +old netsplit a b")
        client.batches["old"]["opened"] -= RudeChatClient.BATCH_LIFETIME_SECONDS + 1
        feed(client, "BATCH +new netsplit a b")
        self.assertEqual(list(client.batches), ["new"])

    def test_a_reconnect_forgets_open_batches(self):
        client = batch_client()
        feed(client, "BATCH +ab netsplit a b")
        client.cap_reset()
        self.assertEqual(client.batches, {})


class Netsplit(unittest.TestCase):
    def test_quits_in_a_netsplit_become_one_line_per_channel(self):
        client = batch_client()
        feed(client, "BATCH +ab netsplit a.net b.net",
             "@batch=ab :alice!u@h QUIT :a.net b.net",
             "@batch=ab :bob!u@h QUIT :a.net b.net",
             "BATCH -ab")
        self.assertEqual(client.shown, ["\x0304(←)\x0F Netsplit a.net ⇄ b.net: 2 users left #x: alice, bob\n"])

    def test_the_user_lists_are_still_updated_for_each_user(self):
        client = batch_client()
        feed(client, "BATCH +ab netsplit a.net b.net", "@batch=ab :alice!u@h QUIT :x", "BATCH -ab")
        self.assertEqual(client.channel_users, {"#x": ["bob", "carol"], "#y": []})

    def test_each_channel_gets_its_own_line_and_history(self):
        client = batch_client()
        feed(client, "BATCH +ab netsplit a b", "@batch=ab :alice!u@h QUIT :x", "BATCH -ab")
        self.assertEqual(len(client.channel_messages["example.net"]["#x"]), 1)
        self.assertEqual(len(client.channel_messages["example.net"]["#y"]), 1)
        self.assertEqual(len(client.shown), 1)  # Only #x is on screen.

    def test_a_long_list_of_names_is_cut(self):
        client = batch_client()
        client.channel_users = {"#x": [f"u{n}" for n in range(12)]}
        lines = [f"@batch=ab :u{n}!u@h QUIT :x" for n in range(12)]
        feed(client, "BATCH +ab netsplit a b", *lines, "BATCH -ab")
        self.assertEqual(client.shown, ["\x0304(←)\x0F Netsplit a ⇄ b: 12 users left #x: u0, u1, u2, u3, u4 and 7 more\n"])

    def test_a_quit_outside_a_batch_is_shown_on_its_own(self):
        client = batch_client()
        feed(client, ":alice!u@h QUIT :bye")
        self.assertEqual(len(client.shown), 1)
        self.assertIn("alice has quit: bye", client.shown[0])

    def test_a_quit_in_a_batch_of_another_type_is_shown_on_its_own(self):
        client = batch_client()
        feed(client, "BATCH +ab example.org/thing", "@batch=ab :alice!u@h QUIT :bye")
        self.assertIn("alice has quit", client.shown[0])

    def test_a_netsplit_nested_in_another_batch_still_counts(self):
        client = batch_client()
        feed(client, "BATCH +outer labeled-response", "@batch=outer BATCH +ab netsplit a b",
             "@batch=ab :alice!u@h QUIT :x", "@batch=outer BATCH -ab", "BATCH -outer")
        self.assertEqual(len(client.shown), 1)
        self.assertIn("Netsplit a ⇄ b: 1 user left #x", client.shown[0])

    def test_the_summary_follows_the_join_part_quit_setting(self):
        client = batch_client()
        client.show_join_part_quit_nick = False
        feed(client, "BATCH +ab netsplit a b", "@batch=ab :alice!u@h QUIT :x", "BATCH -ab")
        self.assertEqual(client.shown, [])
        self.assertEqual([line for lines in client.channel_messages.get("example.net", {}).values() for line in lines], [])

    def test_the_summary_goes_to_a_pop_out(self):
        client = batch_client()
        client.gui.popped_out_channels = {"Example": ["#x"]}
        feed(client, "BATCH +ab netsplit a b", "@batch=ab :alice!u@h QUIT :x", "BATCH -ab")
        self.assertEqual([channel for channel, _ in client.pipes], ["#x"])
        self.assertEqual(client.shown, [])


class Netjoin(unittest.TestCase):
    def test_joins_in_a_netjoin_become_one_line(self):
        client = batch_client()
        client.channel_users = {"#x": []}
        feed(client, "BATCH +nj netjoin a.net b.net",
             "@batch=nj :alice!u@h JOIN #x", "@batch=nj :bob!u@h JOIN #x", "BATCH -nj")
        self.assertEqual(client.shown, ["\x0312(→)\x0F Netjoin a.net ⇄ b.net: 2 users came back to #x: alice, bob\n"])
        self.assertEqual(client.channel_users["#x"], ["alice", "bob"])

    def test_a_join_outside_a_batch_is_shown_on_its_own(self):
        client = batch_client()
        client.channel_users = {"#x": []}
        feed(client, ":alice!u@h JOIN #x")
        self.assertIn("alice has joined channel #x", client.shown[0])


class WhileRegistering(unittest.TestCase):
    """ZNC sends its playback in batches before the welcome is over."""

    def test_a_batch_during_the_welcome_is_handled_not_reported_as_unknown(self):
        import test_cap_end_once as welcome
        case = welcome.CapEndOnce()
        client = case.client()
        client.log_on = True
        with self.assertNoLogs(level="ERROR"):
            case.welcome(client,
                         "@time=2026-12-15T22:05:16.869Z :znc.in BATCH +794b znc.in/playback ####music",
                         "@time=2026-12-15T22:05:16.869Z :znc.in BATCH -794b")
        self.assertEqual(client.batches, {})


if __name__ == "__main__":
    unittest.main()
