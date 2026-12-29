"""Check the operator, server information and search commands. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import types
import os
import unittest
from unittest import mock

import irctokens

from test_capabilities import make_client, RudeChatClient
from rudechat4.Client import client_common
from rudechat4.Client.rude_ircutil import chunked, search_lines, strip_formatting

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Util import config_store
from settings_helper import save, temporary_settings


class Helpers(unittest.TestCase):
    def test_strip_formatting(self):
        text = "\x1b[38;2;1;2;3mbob\x1b[0m: \x02hi\x0304,05 there\x0f"
        self.assertEqual(strip_formatting(text), "bob: hi there")

    def test_search_is_case_insensitive_and_plain(self):
        lines = ["[10:00] \x1b[0mBob\x1b[0m: Hello", "[10:01] al: bye"]
        self.assertEqual(search_lines(lines, "hello"), (1, ["[10:00] Bob: Hello"]))

    def test_search_keeps_the_newest_matches(self):
        total, found = search_lines([f"line {i}" for i in range(10)], "line", limit=3)
        self.assertEqual((total, found), (10, ["line 7", "line 8", "line 9"]))

    def test_chunked(self):
        self.assertEqual(chunked([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]])
        self.assertEqual(chunked([1, 2], 0), [[1], [2]])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class CommandTest(unittest.TestCase):
    def client(self, **settings):
        client = make_client(current_channel="#x", **settings)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.solicited = {}
        client.server = "irc.example.net"
        client.channel_messages = {}
        # What the client starts with before the server sends ISUPPORT.
        client.chanmodes = {'list': ['e', 'I', 'b', 'q'], 'parameter': ['k'], 'setting': ['f', 'l', 'j'],
                            'no_parameter': list("CFLMPQRSTcgimnprstuz")}
        client.mode_to_symbol = {'o': '@', 'v': '+'}
        return client

    def run_command(self, client, text):
        asyncio.run(client._run_command(text))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class SendingFromTabs(CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.nickname = "rude"
        client.use_time_stamp = False
        client.replace_pronouns = False
        client.use_emojis = False
        client.ASCII_ART_MACROS = {"cat": "meow"}
        client.chunks = []

        async def register_user_activity():
            pass

        async def send_message_chunks(chunks, channel, timestamp):
            client.chunks.append((chunks, channel))

        async def append_to_channel_history(channel, line, mode_symbol):
            pass

        client.register_user_activity = register_user_activity
        client.send_message_chunks = send_message_chunks
        client.append_to_channel_history = append_to_channel_history
        client.ansi_color_nickname = lambda nick: nick
        client.color_message_mentions = lambda channel, text: text
        client.get_user_mode = lambda nick, channel: None
        client.get_mode_symbol = lambda mode: ""
        client.casefold = lambda text: text.lower()
        return client

    def type_text(self, client, text):
        asyncio.run(client.handle_user_input(text, "[12:00:00] "))

    def test_info_tabs_are_recognised(self):
        for name in ("!HELP!", "!SEARCH!", "!WHOIS!", "!MENTIONS!"):
            self.assertTrue(RudeChatClient.is_info_tab(name), name)
        for name in ("#chan", "bob", "!ABCDEchannel", "!", "", None):
            self.assertFalse(RudeChatClient.is_info_tab(name), name)

    def test_typing_in_an_info_tab_sends_nothing(self):
        client = self.client()
        client.current_channel = "!SEARCH!"
        self.type_text(client, "hello")
        self.assertEqual(client.chunks, [])
        self.assertIn("read-only tab", client.shown[0])

    def test_me_in_an_info_tab_sends_nothing(self):
        client = self.client()
        client.current_channel = "!HELP!"
        self.run_command(client, "/me waves")
        self.assertEqual(client.sent, [])
        self.assertIn("read-only tab", client.shown[0])

    def test_mac_in_an_info_tab_sends_nothing(self):
        client = self.client()
        client.current_channel = "!SEARCH!"
        self.run_command(client, "/mac cat")
        self.assertEqual(client.sent, [])
        self.assertIn("read-only tab", client.shown[0])

    def test_nothing_is_sent_with_no_channel_selected(self):
        client = self.client()
        client.current_channel = ""
        self.type_text(client, "hello")
        self.run_command(client, "/me waves")
        self.assertEqual(client.chunks + client.sent, [])
        self.assertEqual(len(client.shown), 2)

    def test_a_normal_channel_still_works(self):
        client = self.client()
        self.type_text(client, "hello")
        self.run_command(client, "/me waves")
        self.run_command(client, "/mac cat")
        self.assertEqual(client.chunks, [(["hello"], "#x")])
        self.assertEqual(client.sent, ["PRIVMSG #x :\x01ACTION waves\x01", "PRIVMSG #x :meow"])
        self.assertEqual(list(client.channel_messages["irc.example.net"]), ["#x"])

    def test_a_private_chat_still_works(self):
        client = self.client()
        client.current_channel = "bob"
        self.run_command(client, "/me waves")
        self.assertEqual(client.sent, ["PRIVMSG bob :\x01ACTION waves\x01"])

    def test_a_pop_out_sends_to_its_own_channel(self):
        from rudechat4 import rude_client
        client = self.client()
        client.current_channel = "!SEARCH!"  # What the main window has selected
        token = client_common._pop_out_context.set(("#popped", object()))
        try:
            asyncio.run(client._run_command("/me waves"))
            asyncio.run(client._run_command("/mac cat"))
        finally:
            client_common._pop_out_context.reset(token)
        self.assertEqual(client.sent, ["PRIVMSG #popped :\x01ACTION waves\x01", "PRIVMSG #popped :meow"])
        self.assertEqual(client.shown[0], "* rude waves\n")
        self.assertEqual(list(client.channel_messages["irc.example.net"]), ["#popped"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ModeCommand(CommandTest):
    def test_channel_alone_asks_for_its_modes(self):
        client = self.client()
        self.run_command(client, "/mode #chan")
        self.assertEqual(client.sent, ["MODE #chan"])

    def test_no_arguments_asks_for_the_selected_channel(self):
        client = self.client()
        self.run_command(client, "/mode")
        self.assertEqual(client.sent, ["MODE #x"])

    def test_modes_alone_apply_to_the_selected_channel(self):
        client = self.client()
        self.run_command(client, "/mode +i")
        self.run_command(client, "/mode -l")
        self.assertEqual(client.sent, ["MODE #x +i", "MODE #x -l"])

    def test_modes_without_a_channel_on_screen_show_usage(self):
        client = self.client()
        client.current_channel = ""
        self.run_command(client, "/mode +i")
        self.run_command(client, "/mode")
        self.assertEqual(client.sent, [])
        self.assertEqual(len(client.shown), 2)

    def test_a_ban_with_no_mask_lists_the_bans(self):
        client = self.client()
        self.run_command(client, "/mode #c +b")
        self.run_command(client, "/mode #c b")
        self.assertEqual(client.sent, ["MODE #c +b", "MODE #c b"])

    def test_removing_a_limit_needs_no_parameter(self):
        client = self.client()
        self.run_command(client, "/mode #c -l")
        self.assertEqual(client.sent, ["MODE #c -l"])

    def test_setting_a_limit_needs_one(self):
        client = self.client()
        self.run_command(client, "/mode #c +l")
        self.assertEqual(client.sent, [])
        self.assertIn("needs 1 parameter and got 0", client.shown[0])
        self.run_command(client, "/mode #c +l 50")
        self.assertEqual(client.sent, ["MODE #c +l 50"])

    def test_several_modes_and_parameters_are_sent_together(self):
        client = self.client()
        self.run_command(client, "/mode #c +ov alice bob")
        self.run_command(client, "/mode #c +o-v alice bob")
        self.assertEqual(client.sent, ["MODE #c +ov alice bob", "MODE #c +o-v alice bob"])

    def test_too_few_parameters_for_status_modes_are_refused(self):
        client = self.client()
        self.run_command(client, "/mode #c +ov alice")
        self.assertEqual(client.sent, [])
        self.assertIn("needs 2 parameters and got 1", client.shown[0])

    def test_key_is_needed_when_set_but_not_when_removed(self):
        client = self.client()
        self.run_command(client, "/mode #c -k")
        self.run_command(client, "/mode #c +k")
        self.assertEqual(client.sent, ["MODE #c -k"])

    def test_user_modes_pass_through(self):
        client = self.client()
        self.run_command(client, "/mode rude +iw")
        self.assertEqual(client.sent, ["MODE rude +iw"])

    def test_unknown_letters_are_left_to_the_server(self):
        client = self.client()
        self.run_command(client, "/mode #c +H")
        self.assertEqual(client.sent, ["MODE #c +H"])

    def test_the_servers_own_mode_letters_are_used(self):
        client = self.client()
        client.chanmodes = {'list': ['b'], 'parameter': ['k'], 'setting': ['l'], 'no_parameter': ['i']}
        client.mode_to_symbol = {'o': '@', 'h': '%'}
        self.run_command(client, "/mode #c +h")
        self.assertEqual(client.sent, [])
        self.run_command(client, "/mode #c +h bob")
        self.assertEqual(client.sent, ["MODE #c +h bob"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class WhoisCommand(CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.whois_requested = set()
        client.casefold = lambda text: text.lower()
        return client

    def test_whois_sends_the_query_and_marks_it_as_asked_for(self):
        client = self.client()
        self.run_command(client, "/whois bob")
        self.assertEqual(client.sent, ["WHOIS bob"])
        self.assertEqual(client.whois_requested, {"bob"})

    def test_a_bare_whois_shows_usage_and_changes_nothing(self):
        client = self.client()
        self.run_command(client, "/whois")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.whois_requested, set())
        self.assertEqual(client.shown, ["Usage: /whois <nickname>\n"])

    def test_extra_words_show_usage_and_do_not_query(self):
        client = self.client()
        self.run_command(client, "/whois a b")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.whois_requested, set())
        self.assertEqual(client.shown, ["Usage: /whois <nickname>\n"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class StatusModes(CommandTest):
    def test_op_uses_the_selected_channel(self):
        client = self.client()
        self.run_command(client, "/op bob")
        self.assertEqual(client.sent, ["MODE #x +o bob"])

    def test_channel_argument_and_prefix_are_handled(self):
        client = self.client()
        self.run_command(client, "/voice #other @bob")
        self.assertEqual(client.sent, ["MODE #other +v bob"])

    def test_each_command_sends_its_letter(self):
        client = self.client()
        for command in ("deop", "devoice"):
            self.run_command(client, f"/{command} bob")
        self.assertEqual(client.sent, ["MODE #x -o bob", "MODE #x -v bob"])

    def test_many_nicknames_are_split_by_the_modes_limit(self):
        client = self.client()
        client.isupport["MODES"] = "2"
        self.run_command(client, "/op a b c")
        self.assertEqual(client.sent, ["MODE #x +oo a b", "MODE #x +o c"])

    def test_usage_without_a_nickname_or_channel(self):
        client = self.client()
        self.run_command(client, "/op")
        client.current_channel = ""
        self.run_command(client, "/op bob")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["Usage: /op [channel] <nickname> [nickname...]\n"] * 2)


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Bans(CommandTest):
    def test_known_host_is_banned_by_host(self):
        client = self.client()
        client.user_hostmasks["bob"] = ("bobby", "host.example.com")
        self.run_command(client, "/ban bob")
        self.assertEqual(client.sent, ["MODE #x +b *!*@host.example.com"])

    def test_unknown_host_falls_back_to_the_nickname_and_says_so(self):
        client = self.client()
        self.run_command(client, "/ban bob")
        self.assertEqual(client.sent, ["MODE #x +b bob!*@*"])
        self.assertIn("No host is known for bob", client.shown[0])

    def test_masks_are_used_as_given(self):
        client = self.client()
        self.run_command(client, "/ban #y evil!*@*.example.com troll@host")
        self.assertEqual(client.sent, ["MODE #y +bb evil!*@*.example.com *!troll@host"])

    def test_unban(self):
        client = self.client()
        client.user_hostmasks["bob"] = ("bobby", "host.example.com")
        self.run_command(client, "/unban bob")
        self.assertEqual(client.sent, ["MODE #x -b *!*@host.example.com"])

    def test_kickban_bans_then_kicks(self):
        client = self.client()
        client.user_hostmasks["bob"] = ("bobby", "host.example.com")
        self.run_command(client, "/kickban bob spamming links")
        self.assertEqual(client.sent, ["MODE #x +b *!*@host.example.com", "KICK #x bob :spamming links"])

    def test_kickban_with_a_channel_and_no_reason(self):
        client = self.client()
        self.run_command(client, "/kickban bob #y")
        self.assertEqual(client.sent, ["MODE #y +b bob!*@*", "KICK #y bob"])

    def test_usage(self):
        client = self.client()
        self.run_command(client, "/ban")
        self.run_command(client, "/kickban")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["Usage: /ban [channel] <nickname or mask> [...]\n",
                                        "Usage: /kickban <nickname> [channel] [reason]\n"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class OperAndKnock(CommandTest):
    def test_oper_sends_the_login_and_keeps_the_password_off_screen(self):
        client = self.client()
        self.run_command(client, "/oper admin my secret pass")
        self.assertEqual(client.sent, ["OPER admin my secret pass"])
        self.assertTrue(client.expecting("oper"))
        self.assertNotIn("secret", "".join(client.shown))

    def test_oper_usage(self):
        client = self.client()
        self.run_command(client, "/oper admin")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["Usage: /oper <name> <password>\n"])

    def test_knock(self):
        client = self.client()
        self.run_command(client, "/knock #closed let me in please")
        self.assertEqual(client.sent, ["KNOCK #closed :let me in please"])
        self.run_command(client, "/knock #closed")
        self.assertEqual(client.sent[-1], "KNOCK #closed")

    def test_knock_needs_a_channel(self):
        client = self.client()
        self.run_command(client, "/knock bob")
        self.assertEqual(client.sent, [])

    def test_refused_commands_reach_the_chat(self):
        client = self.client()
        client.add_server_message = lambda text, in_view=False: None
        for line in (":s 464 rude :Password incorrect", ":s 482 rude #x :You're not channel operator"):
            asyncio.run(client.bprtcl_to_server(irctokens.tokenise(line)))
        self.assertEqual(len(client.shown), 2)
        self.assertIn("You're not channel operator", client.shown[1])

    def test_oper_success_is_shown(self):
        client = self.client()
        client.server_name = "Example"
        client.bprtcl_to_client(irctokens.tokenise(":s 381 rude :You are now an IRC operator"))
        self.assertEqual(client.shown, ["Example: You are now an IRC operator\n"])

    def test_time_reply_shows_the_time_string(self):
        client = self.client()
        client.bprtcl_to_client(irctokens.tokenise(":irc.example.net 391 rude irc.example.net :Thursday December 10 2026 -- 12:00:00 +00:00"))
        self.assertEqual(client.shown, ["Server Time from irc.example.net: Thursday December 10 2026 -- 12:00:00 +00:00\n"])

    def test_time_reply_without_a_server_parameter(self):
        client = self.client()
        client.bprtcl_to_client(irctokens.tokenise(":irc.example.net 391 rude :12:00:00"))
        self.assertEqual(client.shown, ["Server Time from irc.example.net: 12:00:00\n"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class WhoisReplies(CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.whois_data = {}
        client.whois_requested = set()
        client.casefold = lambda text: text.lower()
        client.away_users_dict = {}
        return client

    def whois(self, client, *lines):
        client.whois_displayed = []
        client.whois_display = client.whois_displayed.append
        client.saved = []

        async def save(nick):
            client.saved.append(nick)
        client.save_whois_to_file = save
        for line in lines:
            asyncio.run(client.bprtcl_whois_replies(irctokens.tokenise(line)))

    def test_missing_nick_resets_the_request_flag(self):
        client = self.client()
        client.whois_requested = {"ghost"}
        client.prtcl_401(irctokens.tokenise(":s 401 me ghost :No such nick"))
        self.assertEqual(client.whois_requested, set())
        self.whois(client, ":s 318 me ghost :End of /WHOIS list")
        self.assertEqual(client.whois_displayed, [])

    def test_318_alone_resets_the_flag_and_shows_nothing(self):
        client = self.client()
        client.whois_requested = {"ghost"}
        self.whois(client, ":s 318 me ghost :End of /WHOIS list")
        self.assertEqual(client.whois_requested, set())
        self.assertEqual(client.whois_displayed, [])

    def test_away_reply_alone_does_not_break_the_end_of_whois(self):
        client = self.client()
        client.whois_requested = {"bob"}
        self.whois(client, ":s 301 me bob :gone fishing", ":s 318 me bob :End of /WHOIS list")
        self.assertEqual(client.whois_requested, set())
        self.assertEqual(client.whois_displayed, [])

    def test_a_background_reply_does_not_use_up_a_typed_whois(self):
        client = self.client()
        client.whois_requested = {"bob"}   # /whois bob was typed
        self.whois(client,
                   ":s 311 me amy u h * :Amy", ":s 318 me amy :End",   # an away check for amy ends first
                   ":s 311 me bob u h * :Bob", ":s 318 me bob :End")
        self.assertEqual(len(client.whois_displayed), 1)
        self.assertTrue(client.whois_displayed[0].startswith("WHOIS for bob"))
        self.assertEqual(client.whois_requested, set())

    def test_the_request_is_matched_whatever_the_capitals(self):
        client = self.client()
        client.whois_requested = {"bob"}
        self.whois(client, ":s 311 me Bob u h * :Bob", ":s 318 me Bob :End")
        self.assertEqual(len(client.whois_displayed), 1)

    def test_fields_before_311_are_ignored(self):
        client = self.client()
        self.whois(client, ":s 319 me bob :#a #b", ":s 338 me bob 1.2.3.4 :actually using host", ":s 671 me bob :is using a secure connection")
        self.assertEqual(client.whois_data, {})

    def test_full_reply_is_shown_and_saved_under_the_real_nick(self):
        client = self.client()
        client.whois_requested = {"b\\ob"}
        self.whois(client, ":s 311 me b\\ob user host * :Real", ":s 319 me b\\ob :#a", ":s 318 me b\\ob :End")
        self.assertEqual(len(client.whois_displayed), 1)
        self.assertIn("Channels: #a", client.whois_displayed[0])
        self.assertEqual(client.saved, ["b\\ob"])

    def test_saving_a_nick_with_a_backslash_writes_a_file(self):
        import tempfile
        from unittest import mock
        client = self.client()
        client.whois_data = {"b\\ob": {"Username": "u", "Hostname": "h"}}
        with tempfile.TemporaryDirectory() as folder, mock.patch("rudechat4.Client.client_channels.G_CONFIG_DIR", folder):
            asyncio.run(client.save_whois_to_file("b\\ob"))
            with open(os.path.join(folder, "whois", "whois_b_ob.txt"), encoding="utf-8") as saved:
                self.assertIn("*!u@h", saved.read())


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class OwnNicknameColour(CommandTest):
    def client(self, generate=True, **settings):
        client = super().client(**settings)
        client.nickname = "Rude"
        client.gui = types.SimpleNamespace(nickname_colors={"Rude": "#925567", "bob": "#112233"},
                                           main_nickname_color="#39ff14", generate_nickname_colors=generate,
                                           window_fg="#ffffff")
        return client

    def test_your_own_nick_uses_the_chosen_colour_not_the_saved_one(self):
        self.assertIn("38;2;57;255;20m", self.client().ansi_color_nickname("Rude"))

    def test_the_match_ignores_case(self):
        self.assertIn("38;2;57;255;20m", self.client().ansi_color_nickname("rude"))

    def test_other_nicks_keep_their_saved_colour(self):
        self.assertIn("38;2;17;34;51m", self.client().ansi_color_nickname("bob"))

    def test_a_change_in_the_settings_applies_at_once(self):
        client = self.client()
        client.gui.main_nickname_color = "#ff0000"
        self.assertIn("38;2;255;0;0m", client.ansi_color_nickname("Rude"))

    def test_with_generated_colours_off_the_saved_colour_is_used(self):
        client = self.client(generate=False)
        self.assertIn("38;2;146;85;103m", client.ansi_color_nickname("Rude"))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class NickChange(CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.nickname = "rude"
        client.nicknamelen = 30
        client.labels = []
        client.gui = types.SimpleNamespace(update_nick_channel_label=lambda: client.labels.append(client.nickname),
                                           popped_out_channels={}, irc_client=None)
        client.mode_values = ["@", "+"]
        client.user_hostmasks = {}
        client.user_realnames = {}
        client.account_cache = {}
        client.channel_users = {}
        client.update_nickname_colors = lambda data, NICK=False: None
        client.prtcl_NICK_dm_helper = lambda new, old, tokens=None: None
        client.add_server_message = lambda text, in_view=False: None
        return client

    def test_nick_command_waits_for_the_server(self):
        client = self.client()
        self.run_command(client, "/nick fresh")
        self.assertEqual(client.sent, ["NICK fresh"])
        self.assertEqual(client.nickname, "rude")

    def test_the_servers_nick_message_applies_the_change(self):
        client = self.client()
        asyncio.run(client.prtcl_NICK(irctokens.tokenise(":rude!u@h NICK fresh")))
        self.assertEqual(client.nickname, "fresh")
        self.assertEqual(client.labels, ["fresh"])

    def test_someone_elses_nick_change_leaves_ours(self):
        client = self.client()
        asyncio.run(client.prtcl_NICK(irctokens.tokenise(":bob!u@h NICK bobby")))
        self.assertEqual(client.nickname, "rude")

    def nick_change_in_channel(self, client, line):
        client.channel_users = {"#chan": ["@bob", "carol"]}
        client.user_modes = {"#chan": {"bob": {"o"}}}
        client.channel_messages = {}
        client.show_join_part_quit_nick = False
        client.display_user_modes = True
        client.mode_to_symbol = {"o": "@", "v": "+"}
        client.update_user_selector_list = lambda channel: None
        asyncio.run(client.prtcl_NICK(irctokens.tokenise(line)))

    def test_modes_move_with_a_nick_change(self):
        client = self.client()
        self.nick_change_in_channel(client, ":bob!u@h NICK bobby")
        self.assertEqual(client.channel_users["#chan"], ["@bobby", "carol"])
        self.assertEqual(client.user_modes["#chan"], {"bobby": {"o"}})

    def test_someone_taking_the_freed_nick_gets_no_modes(self):
        client = self.client()
        self.nick_change_in_channel(client, ":bob!u@h NICK bobby")
        self.assertEqual(client.get_user_mode("bob", "#chan"), [])
        self.assertEqual(client.get_user_mode("bobby", "#chan"), ["o"])

    def test_a_nick_change_without_modes_adds_none(self):
        client = self.client()
        self.nick_change_in_channel(client, ":carol!u@h NICK carla")
        self.assertEqual(client.user_modes["#chan"], {"bob": {"o"}})

    def test_rejected_nicks_leave_the_nickname_alone(self):
        client = self.client()
        self.run_command(client, "/nick taken")
        asyncio.run(client.prtcl_433(irctokens.tokenise(":s 433 rude taken :Nickname is already in use")))
        self.assertEqual(client.nickname, "rude")


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class NickConflict(CommandTest):
    def client(self, nickname="bob", **settings):
        client = super().client(**settings)
        client.nickname = nickname
        client.nicknamelen = 16
        return client

    def conflict(self, client, rejected=None):
        rejected = rejected or client.nickname
        asyncio.run(client.handle_nickname_conflict(irctokens.tokenise(f":s 433 * {rejected} :Nickname is already in use")))

    def sent_nicks(self, client):
        return [line.split(" ", 1)[1] for line in client.sent if line.startswith("NICK ")]

    def test_a_nick_at_the_limit_is_trimmed_to_fit(self):
        client = self.client("a" * 16)
        self.conflict(client)
        nick = self.sent_nicks(client)[0]
        self.assertLessEqual(len(nick), 16)
        self.assertNotEqual(nick, "a" * 16)
        self.assertTrue(nick[-1].isdigit())

    def test_numbers_are_added_to_the_original_nick_only(self):
        client = self.client("bob")
        for _ in range(4):
            self.conflict(client)
        for nick in self.sent_nicks(client):
            self.assertRegex(nick, r"^bob\d{1,2}$")

    def test_the_same_nick_is_never_sent_twice_in_a_row(self):
        client = self.client("bob")
        with mock.patch("random.randint", side_effect=[5, 5, 5, 6]):
            self.conflict(client)
            self.conflict(client)
        self.assertEqual(self.sent_nicks(client), ["bob5", "bob6"])

    def test_a_server_that_cut_the_nick_sets_the_limit(self):
        client = self.client("abcdefghijkl")
        self.conflict(client, rejected="abcdefghi")
        self.assertLessEqual(len(self.sent_nicks(client)[0]), 9)

    def test_it_gives_up_after_a_few_tries(self):
        client = self.client("bob")
        for _ in range(client.NICK_TRIES):
            self.conflict(client)
        with self.assertRaises(ConnectionError):
            self.conflict(client)
        self.assertEqual(len(self.sent_nicks(client)), client.NICK_TRIES)

    def test_a_new_registration_starts_from_the_real_nick(self):
        client = self.client("bob")
        self.conflict(client)
        self.assertNotEqual(client.nickname, "bob")
        client.restore_base_nickname()
        self.assertEqual(client.nickname, "bob")
        self.conflict(client)
        self.assertRegex(client.nickname, r"^bob\d{1,2}$")

    def test_a_nick_you_chose_yourself_is_kept_on_reconnect(self):
        client = self.client("bob")
        self.conflict(client)
        client.nickname = "chosen"
        client.restore_base_nickname()
        self.assertEqual(client.nickname, "chosen")

    def test_the_fallbacks_are_tried_in_order_then_a_number(self):
        client = self.client("bob")
        client.fallback_nicknames = "bob_, Bob 9bad, bobby"
        for _ in range(3):
            self.conflict(client)
        sent = self.sent_nicks(client)
        self.assertEqual(sent[:2], ["bob_", "bobby"])
        self.assertRegex(sent[2], r"^bob\d{1,2}$")

    def test_fallbacks_do_not_use_up_the_numbered_tries(self):
        client = self.client("bob")
        client.fallback_nicknames = "a b c"
        for _ in range(3 + client.NICK_TRIES):
            self.conflict(client)
        with self.assertRaises(ConnectionError):
            self.conflict(client)

    def test_a_new_registration_starts_from_the_real_nick_after_a_fallback(self):
        client = self.client("bob")
        client.fallback_nicknames = "robert"
        self.conflict(client)
        self.assertTrue(client.trying_fallback())
        client.restore_base_nickname()
        self.assertEqual(client.nickname, "bob")
        self.assertFalse(client.trying_fallback())


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class UnknownCommands(CommandTest):
    def test_an_unknown_command_is_sent_to_the_server_as_typed(self):
        client = self.client()
        self.run_command(client, "/cs help")
        self.run_command(client, "/NS  info   bob")
        self.assertEqual(client.sent, ["cs help", "NS  info   bob"])

    def test_a_known_command_is_not_sent_raw(self):
        client = self.client()
        self.run_command(client, "/time")
        self.assertEqual(client.sent, ["TIME"])

    def test_something_that_is_not_a_word_is_not_sent(self):
        client = self.client()
        self.run_command(client, "/usr/bin/env x")
        self.run_command(client, "/" + "a" * 40)
        self.assertEqual(client.sent, [])
        self.assertEqual(len(client.shown), 2)
        self.assertTrue(client.shown[0].startswith("Unknown command: /usr/bin/env"))

    def test_a_password_in_a_raw_command_stays_out_of_the_debug_log(self):
        for line in ("NS IDENTIFY hunter2", "cs identify #a hunter2", "AUTH bob hunter2", "LOGIN bob hunter2"):
            self.assertNotIn("hunter2", RudeChatClient.hide_secrets(line))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class WelcomeNick(CommandTest):
    def welcome(self, configured, line):
        client = self.client()
        client.nickname = configured
        client.znc_connection = False
        client.sasl_enabled = False
        client.use_nickserv_auth = False
        client.use_auto_join = False
        client.sasl_gave_up = False
        client.labels = []
        client.gui = types.SimpleNamespace(update_nick_channel_label=lambda: client.labels.append(client.nickname),
                                           scroll_on_channel_click=lambda: None)
        chunks = [line.encode(), b""]

        class Reader:
            async def read(self, size):
                return chunks.pop(0)

        client.reader = Reader()
        with self.assertRaises(ConnectionError):
            asyncio.run(client._await_welcome_message())
        return client

    def test_the_welcomed_nick_replaces_the_configured_one(self):
        client = self.welcome("averyveryverylongnickname", ":s 001 averyvery :Welcome\r\n")
        self.assertEqual(client.nickname, "averyvery")
        self.assertEqual(client.labels, ["averyvery"])

    def test_the_same_nick_changes_nothing(self):
        client = self.welcome("rude", ":s 001 rude :Welcome\r\n")
        self.assertEqual((client.nickname, client.labels), ("rude", []))

    def test_a_star_is_not_a_nick(self):
        client = self.welcome("rude", ":s 001 * :Welcome\r\n")
        self.assertEqual(client.nickname, "rude")


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ZncWelcomeNick(CommandTest):
    def welcome(self, *lines):
        client = self.client()
        client.nickname = "bob"
        client.znc_user = "bobznc"
        client.znc_connection = True
        client.sasl_enabled = False
        client.use_nickserv_auth = False
        client.use_auto_join = True
        client.sasl_gave_up = False
        client.away_users_dict = {}
        client.routed = []

        async def prtcl_NICK(tokens):
            client.routed.append(tokens.params[0])

        client.prtcl_NICK = prtcl_NICK
        client.gui = types.SimpleNamespace(update_nick_channel_label=lambda: None, scroll_on_channel_click=lambda: None)
        chunks = [("".join(line + "\r\n" for line in lines)).encode(), b""]

        class Reader:
            async def read(self, size):
                return chunks.pop(0)

        client.reader = Reader()
        with self.assertRaises(ConnectionError):
            asyncio.run(client._await_welcome_message())
        return client

    def test_someone_elses_nick_change_is_not_ours(self):
        client = self.welcome(":alice!u@h NICK alicia")
        self.assertEqual(client.nickname, "bob")
        self.assertEqual(client.routed, ["alicia"])

    def test_the_login_nick_changing_is_adopted(self):
        client = self.welcome(":bobznc!u@h NICK realnick")
        self.assertEqual(client.nickname, "realnick")
        self.assertEqual(client.routed, [])

    def test_only_the_first_login_nick_change_is_adopted(self):
        client = self.welcome(":bobznc!u@h NICK first", ":bobznc!u@h NICK second")
        self.assertEqual(client.nickname, "first")
        self.assertEqual(client.routed, ["second"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class KickReply(CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.nickname = "rude"
        client.auto_rejoin = True
        client.mode_values = ["@", "+"]
        client.channel_users = {"#x": ["@rude", "bob"]}
        client.user_modes = {}
        client.gui = types.SimpleNamespace(irc_client=None, popped_out_channels={})
        client.ansi_color_nickname = lambda nick: nick
        client.update_user_selector_list = lambda channel: None
        client.rejoined = []
        client.removed = []

        async def auto_rejoin_channel(channel):
            client.rejoined.append(channel)

        async def remove_kicked_channel(channel):
            client.removed.append(channel)

        client.auto_rejoin_channel = auto_rejoin_channel
        client.remove_kicked_channel = remove_kicked_channel
        return client

    def kick(self, client, line):
        asyncio.run(client.prtcl_KICK(irctokens.tokenise(line)))

    def test_a_kick_with_too_few_parameters_is_ignored(self):
        client = self.client()
        for line in (":op!u@h KICK", ":op!u@h KICK #x"):
            self.kick(client, line)
        self.assertEqual((client.rejoined, client.removed, client.channel_users), ([], [], {"#x": ["@rude", "bob"]}))

    def test_being_kicked_rejoins(self):
        client = self.client()
        self.kick(client, ":op!u@h KICK #x rude :bye")
        self.assertEqual(client.rejoined, ["#x"])

    def test_being_kicked_without_auto_rejoin_leaves_the_channel(self):
        client = self.client(auto_rejoin=False)
        client.auto_rejoin = False
        self.kick(client, ":op!u@h KICK #x rude :bye")
        self.assertEqual(client.removed, ["#x"])

    def test_someone_else_being_kicked_leaves_us_in_place(self):
        client = self.client()
        self.kick(client, ":op!u@h KICK #x bob :bye")
        self.assertEqual((client.rejoined, client.removed, client.channel_users["#x"]), ([], [], ["@rude"]))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class OpenDm(CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.joined_channels = []
        client.cap_who_for_chan = []
        client.dm_list = []
        client.saves = []

        async def save_dm_list():
            client.saves.append(list(client.dm_list))

        client.save_dm_list = save_dm_list
        client.update_gui_channel_list = lambda: None
        client.loop = types.SimpleNamespace(create_task=lambda coro: asyncio.run(coro))
        return client

    def test_first_dm_on_a_server_with_no_history(self):
        client = self.client()
        client.channel_messages = {}
        client.open_dm("bob")
        self.assertEqual(client.channel_messages, {"irc.example.net": {"bob": []}})
        self.assertEqual(client.joined_channels, ["bob"])
        self.assertEqual(client.shown, ["Opened DM with bob.\n"])

    def test_history_for_keeps_existing_lines(self):
        client = self.client()
        client.channel_messages = {"irc.example.net": {"bob": ["hi\n"]}}
        client.open_dm("bob")
        self.assertEqual(client.channel_messages["irc.example.net"]["bob"], ["hi\n"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ServerNameInFile(CommandTest):
    TEMPLATE = os.path.join(os.path.dirname(__file__), "..", "src", "rudechat4", "DefaultConfig", "libera.rudeserver")

    def load(self, name):
        import tempfile
        with open(self.TEMPLATE, encoding="utf-8") as template, tempfile.TemporaryDirectory() as folder:
            text = template.read().replace("server_name = Libera", f"server_name = {name}")
            temporary_settings(self, folder)
            client = self.client()
            asyncio.run(client.read_config(save("x", text)))

    def test_a_blank_name_takes_the_entry_name_before_history_is_read(self):
        import json
        import tempfile
        from unittest import mock
        from rudechat4.Client import client_history, client_lists
        with open(self.TEMPLATE, encoding="utf-8") as template, tempfile.TemporaryDirectory() as folder:
            text = template.read().replace("server_name = Libera", "server_name =")
            temporary_settings(self, folder)
            client = self.client()
            settings = save("x", text)
            host = client._load_config(settings).get("IRC", "server")
            with open(os.path.join(folder, "channel_messages_None.json"), "w") as old:
                json.dump({host: {"#a": ["mine\n"]}, "elsewhere": {"#b": ["not mine\n"]}}, old)
            with open(os.path.join(folder, f"{host}_ignore_list.txt"), "w") as old:
                old.write("*!a@b\n")
            client.friends = mock.Mock()
            client.replace_dms_in_gui = lambda: None
            client.gui = mock.Mock()
            client.inform_gui = lambda: None
            with mock.patch.object(client_history, "G_CONFIG_DIR", folder), \
                    mock.patch.object(client_lists, "G_CONFIG_DIR", folder):
                asyncio.run(client.read_config(settings))
            self.assertEqual(client.server_name, "x")
            self.assertEqual(client.channel_messages, {host: {"#a": ["mine\n"]}})
            self.assertTrue(os.path.exists(os.path.join(folder, "x_ignore_list.txt")))
            self.assertTrue(os.path.exists(os.path.join(folder, "channel_messages_None.json")))

    def test_bad_names_stop_the_load(self):
        for name in ("my net", "../evil", "a\\b", ".x"):
            with self.assertRaises(ValueError, msg=name) as caught:
                self.load(name)
            self.assertIn("server_name", str(caught.exception))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ServerQueries(CommandTest):
    def test_each_command_sends_its_line(self):
        client = self.client()
        for command in ("/motd", "/admin", "/info", "/version", "/lusers", "/stats u"):
            self.run_command(client, command)
        self.assertEqual(client.sent, ["MOTD", "ADMIN", "INFO", "VERSION", "LUSERS", "STATS u"])

    def test_a_server_name_is_passed_on(self):
        client = self.client()
        self.run_command(client, "/version irc2.example.net")
        self.run_command(client, "/stats u irc2.example.net")
        self.assertEqual(client.sent, ["VERSION irc2.example.net", "STATS u irc2.example.net"])

    def test_usage(self):
        client = self.client()
        for command in ("/stats", "/lusers now", "/info a b"):
            self.run_command(client, command)
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["Usage: /stats <letter> [server]\n", "Usage: /lusers\n", "Usage: /info [server]\n"])

    def test_replies_show_only_while_waiting(self):
        client = self.client()
        client.server_name = "Example"
        client.add_server_message = lambda text, in_view=False: None
        line = ":s 256 rude :Administrative info about s"
        client.prtcl_info_reply(irctokens.tokenise(line))
        self.assertEqual(client.shown, [])
        self.run_command(client, "/admin")
        client.prtcl_info_reply(irctokens.tokenise(line))
        self.assertEqual(client.shown, ["Example: Administrative info about s\n"])

    def test_knock_replies_always_show(self):
        client = self.client()
        client.server_name = "Example"
        client.add_server_message = lambda text, in_view=False: None
        client.prtcl_info_reply(irctokens.tokenise(":s 711 rude #closed :Your KNOCK has been delivered"))
        self.assertEqual(client.shown, ["Example: #closed: Your KNOCK has been delivered\n"])

    def test_expiry(self):
        client = self.client()
        client.expect_reply("info", seconds=-1)
        self.assertFalse(client.expecting("info"))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Search(CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.channel_messages = {"irc.example.net": {
            "#x": ["[10:00] \x1b[0mbob\x1b[0m: Hello world\n", "[10:01] al: bye\n"],
            "#y": ["[10:02] cy: hello there\n"],
        }}
        client.joined_channels = ["#x", "#y"]
        client.cap_who_for_chan = []
        client.server_name = "Example"
        client.gui.channel_topics = {}
        client.gui.update_channel_label = lambda: None
        client.update_gui_channel_list = lambda: None
        client.inserted = []
        client.gui.insert_text_widget = lambda text: client.inserted.append(text)
        return client

    def search_tab(self, client):
        return client.channel_messages["irc.example.net"]["!SEARCH!"]

    def test_results_go_to_the_search_tab(self):
        client = self.client()
        self.run_command(client, "/search HELLO")
        self.assertEqual(self.search_tab(client), [
            "Search for 'HELLO' in #x: 1 match\n", "[10:00] bob: Hello world\n", "_________\n"])
        self.assertIn("!SEARCH!", client.joined_channels)
        self.assertEqual(client.gui.channel_topics["Example"]["!SEARCH!"], "SEARCH")

    def test_chat_gets_a_one_line_summary(self):
        client = self.client()
        self.run_command(client, "/search hello")
        self.assertEqual(client.shown, ["Search for 'hello': 1 match. See !SEARCH! in the channel list.\n"])

    def test_dash_a_searches_every_channel(self):
        client = self.client()
        self.run_command(client, "/search -a hello")
        self.assertEqual(self.search_tab(client)[:3], [
            "Search for 'hello' in every channel: 2 matches\n",
            "#x: [10:00] bob: Hello world\n", "#y: [10:02] cy: hello there\n"])

    def test_dash_a_shows_the_newest_matches_not_the_last_channels(self):
        client = self.client()
        client.channel_messages["irc.example.net"] = {
            "#new": [f"[12:{n:02d}:00] hello new{n}\n" for n in range(40)],
            "#old": [f"[09:{n:02d}:00] hello old{n}\n" for n in range(40)],  # Listed last, but older.
        }
        self.run_command(client, "/search -a hello")
        tab = self.search_tab(client)
        self.assertEqual(tab[0], "Search for 'hello' in every channel: 80 matches, showing the last 50\n")
        self.assertEqual(len([l for l in tab if l.startswith("#old")]), 10)
        self.assertEqual(len([l for l in tab if l.startswith("#new")]), 40)
        self.assertTrue(tab[1].startswith("#old: [09:30:00]"))

    def test_the_search_tab_is_not_searched(self):
        client = self.client()
        self.run_command(client, "/search -a hello")
        self.run_command(client, "/search -a hello")
        self.assertEqual(self.search_tab(client).count("Search for 'hello' in every channel: 2 matches\n"), 2)

    def test_searches_are_added_not_replaced(self):
        client = self.client()
        self.run_command(client, "/search hello")
        self.run_command(client, "/search bye")
        headers = [line for line in self.search_tab(client) if line.startswith("Search for")]
        self.assertEqual(headers, ["Search for 'hello' in #x: 1 match\n", "Search for 'bye' in #x: 1 match\n"])
        self.assertEqual(client.joined_channels.count("!SEARCH!"), 1)

    def test_no_matches(self):
        client = self.client()
        self.run_command(client, "/search nothing here")
        self.assertEqual(self.search_tab(client)[0], "Search for 'nothing here' in #x: no matches\n")
        self.assertEqual(client.shown, ["Search for 'nothing here': no matches. See !SEARCH! in the channel list.\n"])

    def test_the_open_search_tab_is_updated_in_place(self):
        client = self.client()
        client.current_channel = "!SEARCH!"
        self.run_command(client, "/search -a hello")
        self.assertEqual(client.shown, [])
        self.assertEqual(len(client.inserted), 1)
        self.assertIn("Search for 'hello' in every channel: 2 matches", client.inserted[0])

    def test_usage_stays_in_the_chat(self):
        client = self.client()
        self.run_command(client, "/search")
        self.run_command(client, "/search -a")
        self.assertEqual(client.shown, ["Usage: /search [-a] <text>\n"] * 2)
        self.assertNotIn("!SEARCH!", client.channel_messages["irc.example.net"])


class QuoteEcho(CommandTest):
    def quote(self, raw):
        client = self.client()
        sent = []

        async def send_message(line):
            sent.append(line)
            return True

        client.send_message = send_message
        asyncio.run(client._run_command(f"/quote {raw}"))
        self.assertEqual(sent, [raw])  # The server still gets the real line.
        return client.shown

    def test_a_password_is_not_shown_back(self):
        for raw in ("PRIVMSG NickServ :identify hunter2", "privmsg nickserv :identify hunter2", "NS identify hunter2",
                    "PASS hunter2", "OPER admin hunter2", "PRIVMSG *controlpanel :Set Password me hunter2",
                    "JOIN #locked hunter2"):
            with self.subTest(raw=raw):
                shown = self.quote(raw)
                self.assertNotIn("hunter2", "".join(shown))
                self.assertIn("<hidden>", shown[0])

    def test_an_ordinary_line_is_shown_as_typed(self):
        self.assertEqual(self.quote("PRIVMSG #x :hello there"), ["Sent raw command: PRIVMSG #x :hello there\n"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class LongCommandText(CommandTest):
    """/msg, /notice, /me and /broadcast cut a long text into lines a server relays whole."""
    LONG = " ".join(["word"] * 400)  # 1999 bytes

    def client(self, **settings):
        client = SendingFromTabs("test_info_tabs_are_recognised").client(**settings)
        client.chantypes = ["#"]
        client.statusmsg = ""
        client.joined_channels = ["#x"]
        client.dm_list = []
        client.open_dm = lambda nick: None
        client.query_msg_handler = lambda *args: None
        client.dm_name = lambda nick: nick
        client.is_secret_line = lambda target, text: False
        client.known_userhost = lambda nick: None
        client.log_message = lambda *args, **kwargs: None
        client.use_auto_away = False
        client.echo_message_active = lambda: True  # The server echoes, so nothing is drawn here
        client.sent = []

        async def send(line, tags=None):
            client.sent.append(line)
            return True
        client.send_user_message = send

        async def pace(seconds):
            pass
        client.pace = pace
        return client

    def check(self, client, command):
        self.assertGreater(len(client.sent), 1)
        for line in client.sent:
            self.assertLessEqual(len(line.encode()), 500, line)
            self.assertTrue(line.startswith(command), line)
        return " ".join(line.partition(" :")[2] for line in client.sent)

    def test_msg_is_split(self):
        client = self.client()
        self.run_command(client, f"/msg bob {self.LONG}")
        self.assertEqual(self.check(client, "PRIVMSG bob :").split(), self.LONG.split())

    def test_notice_is_split(self):
        client = self.client()
        self.run_command(client, f"/notice bob {self.LONG}")
        self.assertEqual(self.check(client, "NOTICE bob :").split(), self.LONG.split())

    def test_me_is_split_and_each_piece_is_an_action(self):
        client = self.client()
        self.run_command(client, f"/me {self.LONG}")
        for line in client.sent:
            self.assertTrue(line.startswith("PRIVMSG #x :\x01ACTION ") and line.endswith("\x01"))
            self.assertLessEqual(len(line.encode()), 500)
        self.assertGreater(len(client.sent), 1)

    def test_broadcast_is_split_for_each_channel(self):
        client = self.client()
        self.run_command(client, f"/broadcast #x,#y {self.LONG}")
        self.assertEqual({line.split()[1] for line in client.sent}, {"#x", "#y"})

    def test_a_short_text_is_one_line(self):
        client = self.client()
        self.run_command(client, "/msg bob hello there")
        self.assertEqual(client.sent, ["PRIVMSG bob :hello there"])

    def test_msg_and_notice_clear_away(self):
        client = self.client()
        cleared = []

        async def activity():
            cleared.append(1)
        client.register_user_activity = activity
        self.run_command(client, "/msg bob hi")
        self.run_command(client, "/notice bob hi")
        self.assertEqual(len(cleared), 2)

    def test_macro_lines_have_no_line_break_and_blank_ones_are_skipped(self):
        client = self.client()
        client.ASCII_ART_MACROS = {"cat": "a\n\nb\n"}
        self.run_command(client, "/mac cat")
        self.assertEqual(client.sent, ["PRIVMSG #x :a", "PRIVMSG #x :b"])
