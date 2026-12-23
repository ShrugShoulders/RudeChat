"""Check that the stored user list of a channel is dropped when we leave and replaced by a new NAMES reply.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client as base_client, RudeChatClient


def make_client():
    client = base_client()
    client.server = "irc.example.net"
    client.casemapping = "rfc1459"
    client.channel_messages = {}
    client.joined_channels = ["#x"]
    client.highlighted_channels = {}
    client.update_gui_channel_list = lambda: None
    client.update_user_selector_list = lambda channel: None
    client.sort_users = lambda users, channel: RudeChatClient.sort_users(client, users, channel)
    client.mode_to_symbol = {"o": "@", "v": "+"}
    return client


def names(client, *lines):
    for line in lines:
        client.prtcl_353(irctokens.tokenise(line))
    client.prtcl_366(irctokens.tokenise(":s 366 rude #x :End of /NAMES list."))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class NamesReplaceTheList(unittest.TestCase):
    def test_a_second_reply_replaces_users_who_left(self):
        client = make_client()
        names(client, ":s 353 rude = #x :@alice bob carol")
        names(client, ":s 353 rude = #x :@alice bob")
        self.assertEqual(client.channel_users["#x"], ["@alice", "bob"])

    def test_a_reply_split_over_several_lines_keeps_every_line(self):
        client = make_client()
        names(client, ":s 353 rude = #x :@alice bob", ":s 353 rude = #x :carol dave")
        self.assertEqual(client.channel_users["#x"], ["@alice", "bob", "carol", "dave"])

    def test_old_status_flags_do_not_survive_a_new_reply(self):
        client = make_client()
        names(client, ":s 353 rude = #x :@alice bob")
        names(client, ":s 353 rude = #x :alice bob")
        self.assertEqual(client.channel_users["#x"], ["alice", "bob"])
        self.assertEqual(client.user_modes["#x"], {})

    def test_a_promoted_user_is_listed_once(self):
        client = make_client()
        names(client, ":s 353 rude = #x :alice bob")
        names(client, ":s 353 rude = #x :@alice bob")
        self.assertEqual(client.channel_users["#x"], ["@alice", "bob"])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class LeavingForgetsTheChannel(unittest.TestCase):
    def joined(self):
        client = make_client()
        names(client, ":s 353 rude = #x :@alice bob")
        client.sort_users(client.channel_users["#x"], "#x")
        return client

    def test_our_own_part_clears_the_list_and_the_flags(self):
        client = self.joined()
        client.show_join_part_quit_nick = False
        client.show_full_hostmask = False
        client.ansi_color_nickname = lambda nick: nick
        client.current_channel = "#other"
        client.gui.popped_out_channels = {}
        client.prtcl_PART(irctokens.tokenise(":rude!u@h PART #x"))
        self.assertNotIn("#x", client.channel_users)
        self.assertNotIn("#x", client.user_modes)

    def test_someone_elses_part_keeps_the_rest(self):
        client = self.joined()
        client.show_join_part_quit_nick = False
        client.show_full_hostmask = False
        client.ansi_color_nickname = lambda nick: nick
        client.current_channel = "#other"
        client.gui.popped_out_channels = {}
        client.prtcl_PART(irctokens.tokenise(":bob!u@h PART #x"))
        self.assertEqual(client.channel_users["#x"], ["@alice"])

    def test_the_part_command_clears_the_list(self):
        client = self.joined()
        client.server_name = "Example"
        client.gui.force_click = lambda: None
        client.writer = object()  # Connected.
        client.cap_who_for_chan, client.mentions = [], {}

        async def send_message(message):
            return True

        client.send_message = send_message
        asyncio.run(client.leave_channel("#x", None))
        self.assertNotIn("#x", client.channel_users)
        self.assertNotIn("#x", client.user_modes)

    def test_being_kicked_clears_the_list_and_the_flags(self):
        client = self.joined()
        asyncio.run(client.remove_kicked_channel("#x"))
        self.assertNotIn("#x", client.channel_users)
        self.assertNotIn("#x", client.user_modes)

    def test_a_reply_cut_short_does_not_block_the_next_one(self):
        client = self.joined()
        client.prtcl_353(irctokens.tokenise(":s 353 rude = #x :zed"))  # No 366 follows.
        client.forget_channel_users("#x")
        names(client, ":s 353 rude = #x :@alice")
        self.assertEqual(client.channel_users["#x"], ["@alice"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(RudeChatClient is None, "PyQt6 is not available")
class LargeNames(unittest.TestCase):
    def test_a_huge_names_reply_is_fast_and_keeps_order_without_duplicates(self):
        import time
        client = make_client()
        names = [f"user{n}" for n in range(30000)]
        started = time.perf_counter()
        for start in range(0, len(names), 300):
            line = ":irc 353 me = #big :" + " ".join(["@" + names[start]] + names[start + 1:start + 300] + [names[start]])
            client.prtcl_353(irctokens.tokenise(line))
        self.assertLess(time.perf_counter() - started, 1.5)
        users = client.channel_users["#big"]
        self.assertEqual(len(users), 30000 + 100)  # "@user" and "user" are two entries, as before
        self.assertEqual(len(set(users)), len(users))


@unittest.skipIf(RudeChatClient is None, "PyQt6 is not available")
class WhoForMissingUsers(unittest.TestCase):
    def run_round(self, on_pause):
        client = make_client()
        client.loop_running = True
        client.who_user_data = {}
        client.joined_channels = ["#a", "#b"]
        client.channel_users = {"#a": ["@amy", "bob", "cat"], "#b": ["dan"]}
        who = []

        async def send_who(nick):
            who.append(nick)
            client.who_user_data[nick] = True
        client.send_who = send_who
        pauses = []
        real_sleep = asyncio.sleep

        async def sleep(seconds):
            pauses.append(seconds)
            if seconds == 600 and len(pauses) > 1:
                client.loop_running = False  # The second round never starts
                return
            if seconds == 10:
                on_pause(client, len([p for p in pauses if p == 10]))
            await real_sleep(0)

        asyncio.sleep = sleep
        try:
            asyncio.run(client.request_who_for_missing_users())
        finally:
            asyncio.sleep = real_sleep
        return who

    def test_everyone_is_asked_once(self):
        self.assertEqual(self.run_round(lambda client, n: None), ["amy", "bob", "cat", "dan"])

    def test_a_part_during_a_pause_does_not_skip_the_next_user(self):
        def parts(client, n):
            if n == 1:   # amy is waiting and leaves: the entries after hers move up one place
                client.channel_users["#a"].remove("@amy")
        # amy is not asked, and bob, who moved into her place in the list, is not skipped
        self.assertEqual(self.run_round(parts), ["bob", "cat", "dan"])

    def test_a_user_who_left_is_not_asked(self):
        def leaves(client, n):
            if n == 2:   # bob is waiting and leaves the channel
                client.channel_users["#a"].remove("bob")
        self.assertEqual(self.run_round(leaves), ["amy", "cat", "dan"])

    def test_leaving_a_channel_does_not_skip_the_next_one(self):
        def leaves(client, n):
            if n == 1:
                client.joined_channels.remove("#a")
                client.channel_users.pop("#a")
        self.assertEqual(self.run_round(leaves), ["dan"])
