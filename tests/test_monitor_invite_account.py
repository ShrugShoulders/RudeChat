"""Check account-tag, invite-notify and MONITOR. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

from rudechat4.Client import rude_ircutil
from rudechat4.Client.rude_friends import RudeFriends
from test_capabilities import RudeChatClient, make_client as base_client, run


def make_client(**settings):
    client = base_client(**settings)
    client.shown = []
    client.notified = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.friends = RudeFriends()
    client.friends.fold = client.casefold
    client.friends.friend_list = ["alice", "bob"]
    client.gui.popped_out_channels = {}
    client.gui.irc_client = client
    client.gui.trigger_desktop_notification = lambda sender, usrchan, message: client.notified.append((usrchan, message))
    client.channel_messages = {}
    client.server = "irc.example.net"
    client.current_channel = "#chan"
    client.auto_join_invite = False
    client.is_ignored = lambda tokens: False
    client.isupport = {}
    return client


def line(client, text):
    return irctokens.tokenise(text)


class JoinWithin(unittest.TestCase):
    def test_a_short_list_is_one_line(self):
        self.assertEqual(rude_ircutil.join_within("MONITOR + ", ["a", "b"], 400), ["MONITOR + a,b"])

    def test_a_long_list_is_split_inside_the_limit(self):
        names = [f"nick{n:03}" for n in range(200)]
        lines = rude_ircutil.join_within("MONITOR + ", names, 100)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(l.encode()) <= 100 for l in lines))
        self.assertEqual(",".join(l[len("MONITOR + "):] for l in lines), ",".join(names))

    def test_nothing_gives_no_lines(self):
        self.assertEqual(rude_ircutil.join_within("MONITOR + ", [], 100), [])

    def test_one_item_over_the_limit_still_gets_a_line(self):
        self.assertEqual(rude_ircutil.join_within("X ", ["a" * 50], 10), ["X " + "a" * 50])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Capabilities(unittest.TestCase):
    def test_both_are_requested_when_listed(self):
        client = make_client()
        run(client, ":s CAP * LS :account-tag invite-notify away-notify")
        self.assertIn("CAP REQ :account-tag", client.sent)
        self.assertIn("CAP REQ :invite-notify", client.sent)

    def test_neither_is_requested_when_not_listed(self):
        client = make_client()
        run(client, ":s CAP * LS :away-notify")
        self.assertNotIn("CAP REQ :account-tag", client.sent)
        self.assertNotIn("CAP REQ :invite-notify", client.sent)

    def test_a_late_new_asks_for_them(self):
        client = make_client()
        run(client, ":s CAP rude NEW :account-tag invite-notify")
        self.assertEqual(sorted(client.sent), ["CAP REQ :account-tag", "CAP REQ :invite-notify"])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class AskedOnce(unittest.TestCase):
    def test_repeated_new_lines_ask_once(self):
        client = make_client()
        for _ in range(3):
            run(client, ":s CAP rude NEW :account-tag")
        self.assertEqual(client.sent, ["CAP REQ :account-tag"])

    def test_a_new_after_the_ls_does_not_ask_again(self):
        client = make_client()
        run(client, ":s CAP * LS :account-tag server-time")
        client.sent.clear()
        run(client, ":s CAP rude NEW :account-tag")
        self.assertEqual(client.sent, [])

    def test_the_main_capabilities_are_asked_once_too(self):
        client = make_client()
        run(client, ":s CAP * LS :away-notify")
        run(client, ":s CAP * LS :away-notify")
        self.assertEqual(client.sent.count("CAP REQ :away-notify"), 1)

    def test_a_capability_that_was_dropped_can_be_asked_again(self):
        client = make_client()
        run(client, ":s CAP rude NEW :account-tag")
        run(client, ":s CAP rude ACK :account-tag")
        run(client, ":s CAP rude DEL :account-tag")
        run(client, ":s CAP rude NEW :account-tag")
        self.assertEqual(client.sent, ["CAP REQ :account-tag", "CAP REQ :account-tag"])

    def test_a_new_connection_asks_again(self):
        client = make_client()
        run(client, ":s CAP rude NEW :account-tag")
        client.cap_reset()
        run(client, ":s CAP rude NEW :account-tag")
        self.assertEqual(client.sent, ["CAP REQ :account-tag"] * 2)

    def test_a_refused_extra_does_not_end_the_negotiation(self):
        client = make_client()
        run(client, ":s CAP rude NAK :chghost")
        self.assertNotIn("CAP END", client.sent)

    def test_a_refused_main_capability_still_ends_it_when_sasl_is_off(self):
        client = make_client()
        run(client, ":s CAP rude NAK :away-notify")
        self.assertIn("CAP END", client.sent)

    def test_an_ack_goes_to_the_server_tab_and_not_the_chat_view(self):
        client = make_client()
        client.server_tabs = []
        client.add_server_message = lambda text, in_view=False, into=client.server_tabs: into.append(text)
        for cap in ("away-notify", "account-notify", "extended-join"):
            run(client, f":s CAP rude ACK :{cap}")
        self.assertEqual(client.shown, [])
        self.assertEqual(len(client.server_tabs), 3)
        self.assertIn("Capabilities enabled: away-notify", client.server_tabs[0])

    def test_every_ack_and_nak_is_logged(self):
        client = make_client()
        with self.assertLogs(level="INFO") as logs:
            run(client, ":s CAP rude ACK :account-tag")
            run(client, ":s CAP rude ACK :away-notify")
            run(client, ":s CAP rude NAK :chghost")
        text = "\n".join(logs.output)
        self.assertIn("account-tag", text)
        self.assertIn("acknowledged away-notify", text)
        self.assertIn("refused chghost", text)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class AccountTag(unittest.TestCase):
    def test_a_tagged_message_gives_the_account(self):
        client = make_client()
        client.read_account_tag(irctokens.tokenise("@account=carolacct :carol!u@h PRIVMSG #chan :hi"))
        self.assertEqual(client.account_cache, {"carol": "carolacct"})

    def test_an_untagged_message_changes_nothing(self):
        client = make_client()
        client.account_cache["carol"] = "carolacct"
        client.read_account_tag(irctokens.tokenise(":carol!u@h PRIVMSG #chan :hi"))
        self.assertEqual(client.account_cache, {"carol": "carolacct"})

    def test_the_user_data_window_follows(self):
        client = make_client()
        client.who_user_data["carol"] = {"account": ""}
        client.read_account_tag(irctokens.tokenise("@account=carolacct :carol!u@h NOTICE rude :hi"))
        self.assertEqual(client.who_user_data["carol"]["account"], "carolacct")

    def test_a_server_line_with_a_tag_is_not_a_user(self):
        client = make_client()
        client.read_account_tag(irctokens.tokenise("@account=x :irc.example.net NOTICE * :hi"))
        client.read_account_tag(irctokens.tokenise("@account=x PING :abc"))
        self.assertEqual(client.account_cache, {})


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class InviteNotify(unittest.TestCase):
    def invite(self, client, text):
        asyncio.run(client.prtcl_INVITE(irctokens.tokenise(text)))

    def test_an_invite_of_someone_else_is_shown_in_the_channel(self):
        client = make_client()
        self.invite(client, ":op!u@h INVITE dave #chan")
        self.assertEqual(client.shown, ["op has invited dave to #chan\n"])
        self.assertEqual(client.channel_messages["irc.example.net"]["#chan"], ["op has invited dave to #chan\n"])

    def test_it_is_not_shown_in_another_open_channel_but_is_kept(self):
        client = make_client()
        client.current_channel = "#other"
        self.invite(client, ":op!u@h INVITE dave #chan")
        self.assertEqual(client.shown, [])
        self.assertEqual(client.channel_messages["irc.example.net"]["#chan"], ["op has invited dave to #chan\n"])

    def test_it_never_auto_joins(self):
        client = make_client()
        client.auto_join_invite = True
        joined = []

        async def parser(text):
            joined.append(text)

        client.command_parser = parser
        self.invite(client, ":op!u@h INVITE dave #chan")
        self.assertEqual(joined, [])

    def test_an_invite_for_us_still_works(self):
        client = make_client()
        self.invite(client, ":op!u@h INVITE rude #secret")
        self.assertEqual(client.shown, ["op has invited you to join #secret\n"])

    def test_our_nick_in_another_case_is_still_us(self):
        client = make_client()
        client.auto_join_invite = True
        joined = []

        async def parser(text):
            joined.append(text)

        async def join_then_show(channel, key=None, switch=True):
            joined.append(f"/join {channel}")

        client.join_then_show = join_then_show
        self.invite(client, ":op!u@h INVITE RUDE #secret")
        self.assertEqual(joined, ["/join #secret"])

    def test_a_popped_out_channel_gets_the_line(self):
        client = make_client()
        piped = []
        client.gui.popped_out_channels = {"Example": ["#chan"]}
        client.pipe_mode_to_pop_out = lambda text, channel: piped.append((text, channel))
        self.invite(client, ":op!u@h INVITE dave #chan")
        self.assertEqual(piped, [("op has invited dave to #chan\n", "#chan")])
        self.assertEqual(client.shown, [])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Monitor(unittest.TestCase):
    def start(self, client):
        asyncio.run(client.monitor_start())

    def test_friends_are_watched_after_registration(self):
        client = make_client()
        client.isupport = {"MONITOR": "100"}
        self.start(client)
        self.assertEqual(client.sent, ["MONITOR + alice,bob"])

    def test_nothing_is_sent_when_the_server_has_no_monitor(self):
        client = make_client()
        self.start(client)
        self.assertEqual(client.sent, [])

    def test_a_znc_is_left_alone(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        client.znc_connection = True
        self.start(client)
        self.assertEqual(client.sent, [])

    def test_no_friends_sends_nothing(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        client.friends.friend_list = []
        self.start(client)
        self.assertEqual(client.sent, [])

    def test_the_limit_is_kept_and_the_rest_named(self):
        client = make_client()
        client.isupport = {"MONITOR": "1"}
        self.start(client)
        self.assertEqual(client.sent, ["MONITOR + alice"])
        self.assertEqual(len(client.shown), 1)
        self.assertIn("at most 1", client.shown[0])
        self.assertIn("bob", client.shown[0])

    def test_a_long_friend_list_is_sent_in_several_lines(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        client.friends.friend_list = [f"friend{n:03}" for n in range(120)]
        self.start(client)
        self.assertGreater(len(client.sent), 1)
        self.assertTrue(all(len(m.encode()) <= 512 and m.startswith("MONITOR + ") for m in client.sent))
        sent = ",".join(m[len("MONITOR + "):] for m in client.sent).split(",")
        self.assertEqual(sent, client.friends.friend_list)

    def test_a_connect_forgets_who_was_online(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        client.friends.mark_online("alice")
        self.start(client)
        self.assertFalse(client.friends.is_online("alice"))

    def test_an_online_notice_is_said_and_notified_once(self):
        client = make_client()
        client.prtcl_monitor_online(irctokens.tokenise(":s 730 rude :alice!u@h,stranger!u@h"))
        client.prtcl_monitor_online(irctokens.tokenise(":s 730 rude :alice!u@h"))
        self.assertEqual(client.shown, ["alice is online\n"])
        self.assertEqual(client.notified, [("alice", "is Online!")])
        self.assertTrue(client.friends.is_online("alice"))

    def test_an_offline_notice_is_said_only_after_being_online(self):
        client = make_client()
        client.prtcl_monitor_offline(irctokens.tokenise(":s 731 rude :alice,bob"))
        self.assertEqual(client.shown, [])
        client.prtcl_monitor_online(irctokens.tokenise(":s 730 rude :bob!u@h"))
        client.shown.clear()
        client.prtcl_monitor_offline(irctokens.tokenise(":s 731 rude :alice,bob"))
        self.assertEqual(client.shown, ["bob is offline\n"])
        self.assertFalse(client.friends.is_online("bob"))

    def test_the_case_of_a_nickname_does_not_matter(self):
        client = make_client()
        client.prtcl_monitor_online(irctokens.tokenise(":s 730 rude :ALICE!u@h"))
        self.assertTrue(client.friends.is_online("alice"))

    def test_a_full_list_is_reported_and_forgotten(self):
        client = make_client()
        client.monitored = {"bob": "bob"}
        client.prtcl_monitor_full(irctokens.tokenise(":s 734 rude 100 bob :Monitor list is full"))
        self.assertEqual(client.monitored, {})
        self.assertIn("full (100)", client.shown[0])

    def test_watch_plus_adds_to_the_server_list(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        asyncio.run(client.cmd_watch(["/watch", "+carol"]))
        self.assertEqual(client.sent, ["MONITOR + carol"])
        self.assertTrue(client.friends.is_friend("carol"))

    def test_watching_the_same_nick_twice_asks_once(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        asyncio.run(client.cmd_watch(["/watch", "+carol"]))
        asyncio.run(client.cmd_watch(["/watch", "+CAROL"]))
        self.assertEqual(client.sent, ["MONITOR + carol"])

    def test_watch_minus_removes_and_clears_online(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        self.start(client)
        client.sent.clear()
        client.friends.mark_online("bob")
        asyncio.run(client.cmd_watch(["/watch", "-bob"]))
        self.assertEqual(client.sent, ["MONITOR - bob"])
        self.assertFalse(client.friends.is_online("bob"))
        self.assertFalse(client.friends.is_friend("bob"))

    def test_watch_without_monitor_still_works(self):
        client = make_client()
        asyncio.run(client.cmd_watch(["/watch", "+carol"]))
        self.assertEqual(client.sent, [])
        self.assertTrue(client.friends.is_friend("carol"))

    def test_a_new_connection_starts_with_an_empty_list(self):
        client = make_client()
        client.monitored = {"bob": "bob"}
        client.cap_reset()
        self.assertEqual(client.monitored, {})

    def test_a_name_with_a_comma_or_space_is_not_sent(self):
        client = make_client()
        client.isupport = {"MONITOR": ""}
        client.friends.friend_list = ["a,b", "c d", "ok"]
        self.start(client)
        self.assertEqual(client.sent, ["MONITOR + ok"])


if __name__ == "__main__":
    unittest.main()
