"""Check the operator, server information and search commands. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import unittest

import irctokens

from test_capabilities import make_client, RudeChatClient
from rudechat4.Client.rude_ircutil import chunked, search_lines, strip_formatting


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
        self.assertEqual(client.sent, ["PRIVMSG #x :\x01ACTION waves\x01", "PRIVMSG #x :meow\n"])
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
        token = rude_client._pop_out_context.set(("#popped", object()))
        try:
            asyncio.run(client._run_command("/me waves"))
            asyncio.run(client._run_command("/mac cat"))
        finally:
            rude_client._pop_out_context.reset(token)
        self.assertEqual(client.sent, ["PRIVMSG #popped :\x01ACTION waves\x01", "PRIVMSG #popped :meow\n"])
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
        client.whois_user_request = False
        return client

    def test_whois_sends_the_query_and_marks_it_as_asked_for(self):
        client = self.client()
        self.run_command(client, "/whois bob")
        self.assertEqual(client.sent, ["WHOIS bob"])
        self.assertTrue(client.whois_user_request)

    def test_a_bare_whois_shows_usage_and_changes_nothing(self):
        client = self.client()
        self.run_command(client, "/whois")
        self.assertEqual(client.sent, [])
        self.assertFalse(client.whois_user_request)
        self.assertEqual(client.shown, ["Usage: /whois <nickname>\n"])

    def test_extra_words_show_usage_and_do_not_query(self):
        client = self.client()
        self.run_command(client, "/whois a b")
        self.assertEqual(client.sent, [])
        self.assertFalse(client.whois_user_request)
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
        client.add_server_message = lambda text: None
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
        client.whois_user_request = False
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
        client.whois_user_request = True
        client.prtcl_401(irctokens.tokenise(":s 401 me ghost :No such nick"))
        self.assertFalse(client.whois_user_request)
        self.whois(client, ":s 318 me ghost :End of /WHOIS list")
        self.assertEqual(client.whois_displayed, [])

    def test_318_alone_resets_the_flag_and_shows_nothing(self):
        client = self.client()
        client.whois_user_request = True
        self.whois(client, ":s 318 me ghost :End of /WHOIS list")
        self.assertFalse(client.whois_user_request)
        self.assertEqual(client.whois_displayed, [])

    def test_away_reply_alone_does_not_break_the_end_of_whois(self):
        client = self.client()
        client.whois_user_request = True
        self.whois(client, ":s 301 me bob :gone fishing", ":s 318 me bob :End of /WHOIS list")
        self.assertFalse(client.whois_user_request)
        self.assertEqual(client.whois_displayed, [])

    def test_fields_before_311_are_ignored(self):
        client = self.client()
        self.whois(client, ":s 319 me bob :#a #b", ":s 338 me bob 1.2.3.4 :actually using host", ":s 671 me bob :is using a secure connection")
        self.assertEqual(client.whois_data, {})

    def test_full_reply_is_shown_and_saved_under_the_real_nick(self):
        client = self.client()
        client.whois_user_request = True
        self.whois(client, ":s 311 me b\\ob user host * :Real", ":s 319 me b\\ob :#a", ":s 318 me b\\ob :End")
        self.assertEqual(len(client.whois_displayed), 1)
        self.assertIn("Channels: #a", client.whois_displayed[0])
        self.assertEqual(client.saved, ["b\\ob"])

    def test_saving_a_nick_with_a_backslash_writes_a_file(self):
        import tempfile
        from unittest import mock
        client = self.client()
        client.whois_data = {"b\\ob": {"Username": "u", "Hostname": "h"}}
        with tempfile.TemporaryDirectory() as folder, mock.patch("rudechat4.rude_client.G_CONFIG_DIR", folder):
            asyncio.run(client.save_whois_to_file("b\\ob"))
            with open(os.path.join(folder, "whois", "whois_b_ob.txt"), encoding="utf-8") as saved:
                self.assertIn("*!u@h", saved.read())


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
        client.add_server_message = lambda text: None
        line = ":s 256 rude :Administrative info about s"
        client.prtcl_info_reply(irctokens.tokenise(line))
        self.assertEqual(client.shown, [])
        self.run_command(client, "/admin")
        client.prtcl_info_reply(irctokens.tokenise(line))
        self.assertEqual(client.shown, ["Example: Administrative info about s\n"])

    def test_knock_replies_always_show(self):
        client = self.client()
        client.server_name = "Example"
        client.add_server_message = lambda text: None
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


if __name__ == "__main__":
    unittest.main()
