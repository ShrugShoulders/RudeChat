"""Drive RudeChatClient's capability and ISUPPORT handlers with scripted server lines. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import inspect
import os
import re
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import irctokens

try:
    from rudechat4.rude_client import RudeChatClient
except ImportError as e:  # PyQt6 or another GUI dependency is missing.
    RudeChatClient = None
    IMPORT_ERROR = e


class FakeGui:
    irc_client = None
    nickname_colors = {}
    generate_nickname_colors = False
    window_fg = "#000000"

    def scroll_on_channel_click(self):
        pass

    def schedule_nickname_colors_save(self, bak_rewrite=False):
        pass


def make_client(**settings):
    client = RudeChatClient.__new__(RudeChatClient)
    client.sent = []
    client.log_on = False
    client.use_auto_away = False
    client.away_users_dict = {}
    client.server_name = "Example"
    client.nickname = "rude"
    client.gui = FakeGui()
    client.sasl_enabled = False
    client.znc_connection = False
    client.away_notify = client.account_notify = client.extended_join = False
    client.chantypes = ["#"]
    client.current_channel = None
    client.pending_parts = []
    client.playback_since = client.playback_from = 0
    client.mode_values = ["@", "+"]
    client.mode_to_symbol = {}
    client.channel_users = {}
    client.names_pending = set()
    client.ctcp_replies = {}
    client.ignore_list = []
    client.account_cache = {}
    client.ctcp_pings = {}
    client.ping_reply_shown = False
    client.tasks = {}
    client.ctcp_reply_times = []
    client.use_logging = False
    client.notify_private_messages = False   # The tests that look for this alert turn it on
    client.use_beep_noise = False
    client.user_modes = {}
    client.who_user_data = {}
    client.user_hostmasks = {}
    client.user_realnames = {}
    client.show_text = lambda text, store=True: None
    client.add_server_message = lambda text, in_view=False: None
    client.get_mode_lists = lambda: None
    client.proxy_type = 'none'
    client.proxy_host = ''
    client.proxy_port = 9050
    client.proxy_username = client.proxy_password = ''
    client.__dict__.update(settings)
    client.cap_reset()
    client.sasl_reset()

    async def send_message(message):
        client.sent.append(message)
        return True

    client.send_message = send_message
    return client


def run(client, line):
    return asyncio.run(client.prtcl_CAP(irctokens.tokenise(line)))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Capabilities(unittest.TestCase):
    def test_extras_are_requested_only_when_listed(self):
        client = make_client()
        run(client, ":s CAP * LS :server-time multi-prefix sasl=PLAIN away-notify")
        self.assertIn("CAP REQ :server-time", client.sent)
        self.assertIn("CAP REQ :multi-prefix", client.sent)
        self.assertNotIn("CAP REQ :chghost", client.sent)
        self.assertNotIn("CAP REQ :userhost-in-names", client.sent)

    def test_multiline_list_waits_for_the_last_line(self):
        client = make_client()
        run(client, ":s CAP * LS * :server-time")
        self.assertEqual(client.sent, [])
        run(client, ":s CAP * LS :chghost")
        self.assertIn("CAP REQ :server-time", client.sent)
        self.assertIn("CAP REQ :chghost", client.sent)

    def test_ack_of_an_extra_is_remembered_and_sends_no_cap_end(self):
        client = make_client()
        run(client, ":s CAP * LS :server-time")
        client.sent.clear()
        run(client, ":s CAP rude ACK :server-time")
        self.assertIn("server-time", client.enabled_caps)
        self.assertEqual(client.sent, [])

    def test_ack_of_a_main_capability_still_ends_negotiation(self):
        client = make_client()
        run(client, ":s CAP rude ACK :away-notify")
        self.assertTrue(client.away_notify)
        self.assertEqual(client.sent, ["CAP END"])

    def test_new_requests_the_extras_after_registration(self):
        client = make_client()
        run(client, ":s CAP rude NEW :setname")
        self.assertEqual(client.sent, ["CAP REQ :setname"])

    def test_acks_of_the_three_main_capabilities_send_one_cap_end(self):
        client = make_client()
        for cap in ("away-notify", "account-notify", "extended-join"):
            run(client, f":s CAP rude ACK :{cap}")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_naks_of_the_three_main_capabilities_send_one_cap_end(self):
        client = make_client()
        for cap in ("away-notify", "account-notify", "extended-join"):
            run(client, f":s CAP rude NAK :{cap}")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_an_ack_then_a_nak_send_one_cap_end(self):
        client = make_client()
        run(client, ":s CAP rude ACK :away-notify")
        run(client, ":s CAP rude NAK :account-notify")
        self.assertEqual(client.sent, ["CAP END"])

    def test_a_new_connection_may_send_cap_end_again(self):
        client = make_client()
        run(client, ":s CAP rude ACK :away-notify")
        client.cap_reset()
        run(client, ":s CAP rude ACK :away-notify")
        self.assertEqual(client.sent.count("CAP END"), 2)

    def test_with_sasl_on_an_ack_of_another_capability_sends_no_cap_end(self):
        client = make_client(sasl_enabled=True)
        run(client, ":s CAP rude ACK :away-notify")
        self.assertEqual(client.sent, [])

    def test_refusing_sasl_ends_negotiation_once(self):
        client = make_client(sasl_enabled=True)
        run(client, ":s CAP rude NAK :sasl")
        run(client, ":s CAP rude NAK :away-notify")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def new(self, line, **settings):
        client = make_client(**settings)
        run(client, line)
        return client

    def test_new_with_several_capabilities_requests_each_wanted_one(self):
        client = self.new(":s CAP rude NEW :away-notify account-notify extended-join")
        self.assertEqual(client.sent, ["CAP REQ :away-notify", "CAP REQ :account-notify", "CAP REQ :extended-join"])

    def test_new_with_one_capability_requests_just_that_one(self):
        client = self.new(":s CAP rude NEW :account-notify")
        self.assertEqual(client.sent, ["CAP REQ :account-notify"])

    def test_new_skips_a_capability_that_is_already_on(self):
        client = self.new(":s CAP rude NEW :away-notify account-notify", away_notify=True)
        self.assertEqual(client.sent, ["CAP REQ :account-notify"])

    def test_new_names_are_matched_with_a_value_and_in_any_case(self):
        client = self.new(":s CAP rude NEW :Away-Notify=1 account-notify")
        self.assertEqual(client.sent, ["CAP REQ :away-notify", "CAP REQ :account-notify"])

    def test_new_does_not_match_part_of_a_name(self):
        client = self.new(":s CAP rude NEW :away-notify-extra")
        self.assertEqual(client.sent, [])

    def test_new_requests_the_main_capabilities_on_an_ordinary_server_too(self):
        client = self.new(":s CAP rude NEW :away-notify account-notify extended-join", znc_connection=False)
        self.assertEqual(client.sent, ["CAP REQ :away-notify", "CAP REQ :account-notify", "CAP REQ :extended-join"])

    def test_new_on_a_znc_connection_does_the_same(self):
        client = self.new(":s CAP rude NEW :away-notify", znc_connection=True)
        self.assertEqual(client.sent, ["CAP REQ :away-notify"])

    def test_new_sends_no_cap_end(self):
        for settings in ({}, {"znc_connection": True}, {"sasl_enabled": True}):
            client = self.new(":s CAP rude NEW :away-notify account-notify", **settings)
            self.assertNotIn("CAP END", client.sent, settings)

    def test_new_mixes_main_and_extra_capabilities(self):
        client = self.new(":s CAP rude NEW :away-notify setname")
        self.assertEqual(client.sent, ["CAP REQ :away-notify", "CAP REQ :setname"])

    def test_new_does_not_wait_between_requests(self):
        waited = []

        async def record(seconds):
            waited.append(seconds)

        with mock.patch("rudechat4.rude_client.asyncio.sleep", record):
            self.new(":s CAP rude NEW :away-notify account-notify extended-join")
        self.assertEqual(waited, [])

    def test_the_ack_of_a_late_capability_sends_no_second_cap_end(self):
        client = self.new(":s CAP rude NEW :away-notify")
        client.cap_end_sent = True  # Registration ended with the first CAP END.
        client.sent.clear()
        run(client, ":s CAP rude ACK :away-notify")
        self.assertTrue(client.away_notify)
        self.assertEqual(client.sent, [])

    def test_del_forgets_the_capability(self):
        client = make_client(away_notify=True)
        run(client, ":s CAP * LS :server-time away-notify")
        run(client, ":s CAP rude ACK :server-time")
        run(client, ":s CAP rude DEL :server-time away-notify")
        self.assertNotIn("server-time", client.enabled_caps)
        self.assertNotIn("server-time", client.server_caps)
        self.assertFalse(client.away_notify)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class MessageTime(unittest.TestCase):
    def test_server_time_tag_is_used(self):
        client = make_client()
        tokens = irctokens.tokenise("@time=2026-03-04T05:06:07.000Z :a!b@c PRIVMSG #x :hi")
        self.assertEqual(client.message_time(tokens).astimezone().year, 2026)

    def test_missing_tag_falls_back_to_now(self):
        client = make_client()
        tokens = irctokens.tokenise(":a!b@c PRIVMSG #x :hi")
        self.assertGreater(client.message_time(tokens).year, 2000)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Names(unittest.TestCase):
    def test_multi_prefix_and_userhost_are_reduced_to_the_usual_entry(self):
        client = make_client()
        client.prtcl_353(irctokens.tokenise(":s 353 rude = #x :@+alice!a@h bob!b@h +carol"))
        self.assertEqual(client.channel_users["#x"], ["@alice", "bob", "+carol"])

    def test_plain_entries_are_unchanged(self):
        client = make_client()
        client.prtcl_353(irctokens.tokenise(":s 353 rude = #x :@alice bob"))
        self.assertEqual(client.channel_users["#x"], ["@alice", "bob"])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class HostAndName(unittest.TestCase):
    def test_chghost_updates_the_stored_user(self):
        client = make_client(who_user_data={"bob": {"username": "old", "host": "old.example"}})
        client.prtcl_CHGHOST(irctokens.tokenise(":bob!old@old.example CHGHOST new new.example"))
        self.assertEqual(client.who_user_data["bob"]["username"], "new")
        self.assertEqual(client.who_user_data["bob"]["host"], "new.example")

    def test_chghost_for_an_unknown_user_does_nothing(self):
        client = make_client()
        client.prtcl_CHGHOST(irctokens.tokenise(":bob!a@b CHGHOST new new.example"))
        self.assertEqual(client.who_user_data, {})

    def test_setname_keeps_the_hop_count(self):
        client = make_client(who_user_data={"bob": {"who_message": "0 Old Name"}})
        client.prtcl_SETNAME(irctokens.tokenise(":bob!a@b SETNAME :New Name"))
        self.assertEqual(client.who_user_data["bob"]["who_message"], "0 New Name")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Isupport(unittest.TestCase):
    def isupport(self, client, line):
        client.prtcl_005(irctokens.tokenise(line))

    def test_tokens_are_stored_and_the_useful_ones_applied(self):
        client = make_client()
        self.isupport(client, ":s 005 rude CASEMAPPING=ascii STATUSMSG=@+ WHOX MONITOR=100 :are supported")
        self.assertEqual(client.casemapping, "ascii")
        self.assertEqual(client.statusmsg, "@+")
        self.assertEqual(client.isupport["WHOX"], "")
        self.assertEqual(client.isupport["MONITOR"], "100")

    def test_negated_token_is_removed(self):
        client = make_client()
        self.isupport(client, ":s 005 rude MONITOR=100 :are supported")
        self.isupport(client, ":s 005 rude -MONITOR :are supported")
        self.assertNotIn("MONITOR", client.isupport)

    def test_our_own_nickname_is_not_stored_as_a_token(self):
        client = make_client()
        self.isupport(client, ":s 005 rude CASEMAPPING=ascii WHOX :are supported")
        self.assertEqual(sorted(client.isupport), ["CASEMAPPING", "WHOX"])

    def test_the_first_token_is_read_when_the_nickname_is_skipped(self):
        client = make_client()
        self.isupport(client, ":s 005 rude MONITOR=100 :are supported")
        self.assertEqual(client.isupport, {"MONITOR": "100"})

    def test_prefix_sets_the_status_symbols(self):
        client = make_client()
        self.isupport(client, ":s 005 rude PREFIX=(qaohv)~&@%+ :are supported")
        self.assertEqual(client.mode_to_symbol, {"q": "~", "a": "&", "o": "@", "h": "%", "v": "+"})

    def test_an_empty_prefix_means_no_status_symbols(self):
        client = make_client()
        client.mode_to_symbol = {"o": "@", "v": "+"}
        self.isupport(client, ":s 005 rude PREFIX= :are supported")
        self.assertEqual(client.mode_to_symbol, {})

    def test_an_empty_prefix_does_not_hide_the_tokens_after_it(self):
        client = make_client()
        self.isupport(client, ":s 005 rude PREFIX= CHANTYPES=#& NICKLEN=20 CHANMODES=b,k,l,imnt :are supported")
        self.assertEqual(client.chantypes, ["#", "&"])
        self.assertEqual(client.nicknamelen, 20)
        self.assertEqual(client.chanmodes["list"], ["b"])

    def test_an_unreadable_prefix_keeps_the_old_symbols_and_the_later_tokens(self):
        client = make_client()
        client.mode_to_symbol = {"o": "@"}
        self.isupport(client, ":s 005 rude PREFIX=ov CHANTYPES=# :are supported")
        self.assertEqual(client.mode_to_symbol, {"o": "@"})
        self.assertEqual(client.chantypes, ["#"])

    def test_a_token_with_a_bad_number_does_not_hide_the_ones_after_it(self):
        client = make_client()
        self.isupport(client, ":s 005 rude NICKLEN=abc CHANTYPES=#& :are supported")
        self.assertEqual(client.chantypes, ["#", "&"])

    def test_direct_message_check_uses_the_casemapping(self):
        client = make_client(nickname="Rude[")
        self.assertTrue(client.is_direct_message("rude{"))
        client.casemapping = "ascii"
        self.assertFalse(client.is_direct_message("rude{"))


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ListsAndReplies(unittest.TestCase):
    def client(self):
        client = make_client()
        client.shown = []
        client.server_messages = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.add_server_message = lambda text, in_view=False: client.server_messages.append(text)
        client.pop_out_window = lambda channel: None
        return client

    def to_client(self, client, line):
        client.bprtcl_to_client(irctokens.tokenise(line))

    def test_invite_exception_and_quiet_entries(self):
        client = self.client()
        self.to_client(client, ":s 346 rude #x *!*@a.example setter 0")
        self.to_client(client, ":s 348 rude #x *!*@b.example setter 0")
        self.to_client(client, ":s 728 rude #x q *!*@c.example setter 0")
        self.assertEqual(client.shown, [
            "Channel: #x, Invite mask: *!*@a.example, Set by: setter, Timestamp: 1970-01-01 00:00:00 UTC\n",
            "Channel: #x, Exception mask: *!*@b.example, Set by: setter, Timestamp: 1970-01-01 00:00:00 UTC\n",
            "Channel: #x, Quiet mask: *!*@c.example, Set by: setter, Timestamp: 1970-01-01 00:00:00 UTC\n",
        ])

    def test_list_ends(self):
        client = self.client()
        for line in (":s 347 rude #x :End", ":s 349 rude #x :End", ":s 729 rude #x q :End"):
            self.to_client(client, line)
        self.assertEqual([t.split(":")[0] for t in client.shown],
                         ["End of invite list for channel", "End of exception list for channel", "End of quiet list for channel"])

    def test_ban_entry_with_no_setter_does_not_fail(self):
        client = self.client()
        self.to_client(client, ":s 367 rude #x *!*@d.example")
        self.assertEqual(client.shown, ["Channel: #x, Banmask: *!*@d.example, Set by: unknown, Timestamp: unknown\n"])

    def test_fail_and_warn_reach_the_chat_and_note_does_not(self):
        client = self.client()
        client.prtcl_standard_reply(irctokens.tokenise(":s FAIL JOIN NEED_REGISTRATION #x :Log in first"))
        client.prtcl_standard_reply(irctokens.tokenise(":s NOTE * DEPRECATED :Old command"))
        self.assertEqual(client.shown, ["Example: FAIL JOIN NEED_REGISTRATION #x: Log in first\n"])
        self.assertEqual(len(client.server_messages), 2)

    def test_extra_whois_numerics_are_collected(self):
        client = self.client()
        client.whois_data = {"bob": {"Username": "u"}}
        for line in (":s 276 rude bob :has client certificate fingerprint abc",
                     ":s 335 rude bob :is a bot",
                     ":s 320 rude bob :is a special user",
                     ":s 310 rude bob :is available for help"):
            asyncio.run(client.bprtcl_whois_replies(irctokens.tokenise(line)))
        data = client.whois_data["bob"]
        self.assertEqual(data["Certificate Fingerprint"], "has client certificate fingerprint abc")
        self.assertEqual(data["Bot"], "is a bot")
        self.assertEqual(data["Note"], "is a special user")
        self.assertEqual(data["Helper"], "is available for help")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Hostmasks(unittest.TestCase):
    def test_names_with_userhost_are_stored(self):
        client = make_client()
        client.prtcl_353(irctokens.tokenise(":s 353 rude = #x :@+alice!a@h.example bob"))
        self.assertEqual(client.user_hostmasks, {"alice": ("a", "h.example")})

    def test_plain_names_store_nothing(self):
        client = make_client()
        client.prtcl_353(irctokens.tokenise(":s 353 rude = #x :@alice bob"))
        self.assertEqual(client.user_hostmasks, {})

    def test_known_userhost_prefers_who_data(self):
        client = make_client(who_user_data={"bob": {"username": "w", "host": "who.example"}})
        client.user_hostmasks["bob"] = ("n", "names.example")
        self.assertEqual(client.known_userhost("bob"), ("w", "who.example"))

    def test_known_userhost_falls_back_to_the_hostmask(self):
        client = make_client()
        client.user_hostmasks["bob"] = ("n", "names.example")
        self.assertEqual(client.known_userhost("bob"), ("n", "names.example"))
        self.assertIsNone(client.known_userhost("nobody"))

    def test_user_details_from_a_hostmask_lists_shared_channels(self):
        client = make_client(channel_users={"#x": ["@bob"], "#y": ["carol"], "#z": ["bob"]})
        client.user_hostmasks["bob"] = ("n", "names.example")
        details = client.user_details("bob")
        self.assertEqual(details["username"], "n")
        self.assertEqual(details["host"], "names.example")
        self.assertEqual(details["shared-channels"], "#x, #z")

    def test_user_details_is_none_when_nothing_is_known(self):
        self.assertIsNone(make_client().user_details("nobody"))

    def test_user_details_returns_who_data_when_present(self):
        who = {"nickname": "bob", "username": "w", "host": "h"}
        client = make_client(who_user_data={"bob": who})
        self.assertIs(client.user_details("bob"), who)

    def test_chghost_updates_the_hostmask(self):
        client = make_client()
        client.user_hostmasks["bob"] = ("old", "old.example")
        client.prtcl_CHGHOST(irctokens.tokenise(":bob!old@old.example CHGHOST new new.example"))
        self.assertEqual(client.user_hostmasks["bob"], ("new", "new.example"))

    def test_note_hostmask_ignores_missing_parts(self):
        client = make_client()
        client.note_hostmask("bob", None, "h")
        client.note_hostmask("bob", "u", "")
        self.assertEqual(client.user_hostmasks, {})


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ListCommands(unittest.TestCase):
    def client(self, chanmodes_list=("e", "I", "b", "q"), **isupport):
        client = make_client(current_channel="#x", chanmodes={"list": list(chanmodes_list)})
        client.isupport.update(isupport)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        return client

    def run_command(self, client, text):
        asyncio.run(client._run_command(text))

    def test_each_command_sends_its_mode(self):
        client = self.client()
        for command in ("/invitelist", "/exceptlist", "/quietlist"):
            self.run_command(client, command)
        self.assertEqual(client.sent, ["MODE #x +I", "MODE #x +e", "MODE #x +q"])

    def test_channel_argument_is_used(self):
        client = self.client()
        self.run_command(client, "/invitelist #other")
        self.assertEqual(client.sent, ["MODE #other +I"])

    def test_isupport_names_the_letters(self):
        client = self.client(chanmodes_list=("b", "X", "Y"), INVEX="X", EXCEPTS="Y")
        self.run_command(client, "/invitelist")
        self.run_command(client, "/exceptlist")
        self.assertEqual(client.sent, ["MODE #x +X", "MODE #x +Y"])

    def test_missing_list_is_reported_and_nothing_is_sent(self):
        client = self.client(chanmodes_list=("b",))
        self.run_command(client, "/quietlist")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["Example does not have that list.\n"])

    def test_no_channel_shows_usage(self):
        client = self.client()
        client.current_channel = ""
        self.run_command(client, "/exceptlist")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["Usage: /exceptlist [channel]\n"])

    def test_a_nickname_is_not_a_channel(self):
        client = self.client()
        self.run_command(client, "/invitelist someone")
        self.assertEqual(client.sent, [])


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class HelpText(unittest.TestCase):
    def commands_in_the_parser(self):
        source = inspect.getsource(RudeChatClient._run_command)
        names = set()
        for case in re.findall(r'^            case ("[^:]+?"(?: \| "[^:]+?")*):', source, re.M):
            names.update(re.findall(r'"([a-z]+)"', case))
        return names

    def test_every_command_is_in_the_help(self):
        help_lines = [line for lines in make_client().help_categories().values() for line in lines]
        help_commands = {match.lower() for line in help_lines for match in re.findall(r"(?<![\w/])/([A-Za-z]+)", line)}
        commands = self.commands_in_the_parser()
        self.assertGreater(len(commands), 30)  # The pattern found the commands.
        self.assertEqual(sorted(commands - help_commands), [])

    def test_tab_completion_knows_every_command(self):
        from rudechat4.Components.rude_input_filters import COMMAND_LIST
        self.assertEqual(sorted(self.commands_in_the_parser() - set(COMMAND_LIST)), [])

    def test_the_help_has_no_command_the_parser_lacks(self):
        help_lines = [line for lines in make_client().help_categories().values() for line in lines]
        listed = {match.lower() for line in help_lines if re.match(r"/[A-Za-z]+ ", line) or re.match(r"/[A-Za-z]+:", line)
                  for match in re.findall(r"^/([A-Za-z]+)", line)}
        self.assertEqual(sorted(listed - self.commands_in_the_parser()), [])


if __name__ == "__main__":
    unittest.main()
