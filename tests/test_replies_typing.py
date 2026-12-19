"""Replies, reactions and typing: the client tags (+draft/reply, +draft/react, +typing)."""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client, RudeChatClient


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class RepliesAndTyping(unittest.TestCase):
    def client(self, tags=True):
        client = make_client()
        client.server = "example.net"
        client.channel_messages = {"example.net": {"#chat": []}}
        client.joined_channels = ["#chat", "bob"]
        client.dm_list = []
        client.current_channel = "#chat"
        client.nickname = "me"
        client.shown, client.sent = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.ansi_color_nickname = lambda nick: nick
        client.is_displayed = lambda: True
        client.pop_out_window = lambda channel: None
        client.use_time_stamp = False
        client.send_typing = client.show_typing = True
        client.enabled_caps.update({"message-tags"} if tags else set())
        client.sendable_channel = lambda dcc_chat=False: client.current_channel
        client.isupport["CLIENTTAGDENY"] = ""

        async def send_message(message, tags=None):
            client.sent.append((message, tags))
            return True

        client.send_message = send_message
        return client

    def live(self, client, line, tab="#chat"):
        tokens = irctokens.tokenise(line)
        client.remember_message(tab, tokens)
        return tokens

    def test_a_message_is_found_by_its_msgid(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello there")
        self.assertEqual(client.find_message("#CHAT", msgid="a1")["nick"], "bob")

    def test_a_message_without_an_id_is_not_found(self):
        client = self.client()
        self.live(client, ":bob!u@h PRIVMSG #chat :hello")
        self.assertIsNone(client.find_message("#chat"))

    def test_ctcp_other_than_actions_is_not_remembered(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :\x01VERSION\x01")
        self.live(client, "@msgid=a2 :bob!u@h PRIVMSG #chat :\x01ACTION waves\x01")
        self.assertEqual(client.find_message("#chat")["text"], "waves")

    def test_the_memory_is_bounded(self):
        client = self.client()
        client.RECENT_MESSAGES = 5
        for number in range(12):
            self.live(client, f"@msgid=m{number} :bob!u@h PRIVMSG #chat :x{number}")
        self.assertEqual(len(client.recent_messages["#chat"]), 5)
        self.assertIsNone(client.find_message("#chat", msgid="m0"))

    def test_a_line_on_screen_leads_back_to_its_message(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello there")
        for line in ("[12:00:01] <@bob> hello there", "<bob> hello there", "[12:00:01] <+bob> hello there"):
            self.assertEqual(client.message_from_line("#chat", line)["msgid"], "a1", line)
        self.assertIsNone(client.message_from_line("#chat", "<amy> hello there"))
        self.assertIsNone(client.message_from_line("#chat", "-- topic changed"))

    def test_an_action_line_leads_back_too(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :\x01ACTION waves\x01")
        self.assertEqual(client.message_from_line("#chat", "* bob waves")["msgid"], "a1")

    def test_a_reply_names_what_it_answers(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello there")
        self.assertEqual(client.reply_prefix("#chat", "a1"), "\x0314(↪ bob: hello there)\x0F ")
        self.assertEqual(client.reply_prefix("#chat", "zzz"), "\x0314(↪ a message)\x0F ")
        self.assertEqual(client.reply_prefix("#chat", None), "")

    def test_a_long_original_is_shortened(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :" + "word " * 30)
        self.assertLessEqual(len(client.preview(client.find_message("#chat", msgid="a1"))), client.PREVIEW_CHARS)

    def test_formatting_is_left_out_of_the_preview(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :\x02bold\x02 text")
        self.assertEqual(client.preview(client.find_message("#chat", msgid="a1")), "bold text")

    def test_a_reply_sends_the_tag_once(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        client.start_reply("#chat", client.find_message("#chat", msgid="a1"))
        self.assertEqual(client.take_reply_tags("#chat"), {"+draft/reply": "a1"})
        self.assertIsNone(client.take_reply_tags("#chat"))

    def test_a_reply_waits_for_its_own_tab(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        client.start_reply("#chat", client.find_message("#chat", msgid="a1"))
        self.assertIsNone(client.take_reply_tags("#other"))
        self.assertEqual(client.take_reply_tags("#CHAT"), {"+draft/reply": "a1"})

    def test_no_reply_tag_when_the_server_does_not_relay_tags(self):
        client = self.client(tags=False)
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        client.start_reply("#chat", client.find_message("#chat", msgid="a1"))
        self.assertIsNone(client.take_reply_tags("#chat"))

    def test_clienttagdeny_stops_a_tag(self):
        client = self.client()
        client.isupport["CLIENTTAGDENY"] = "*,-draft/reply"
        self.assertTrue(client.client_tag_ok("draft/reply"))
        self.assertFalse(client.client_tag_ok("typing"))
        client.isupport["CLIENTTAGDENY"] = "typing"
        self.assertFalse(client.client_tag_ok("typing"))
        self.assertTrue(client.client_tag_ok("draft/reply"))

    def test_the_reply_notice_shows_in_its_tab_only(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        client.start_reply("#chat", client.find_message("#chat", msgid="a1"))
        self.assertEqual(client.reply_status(), "Replying to bob: hello")
        client.current_channel = "#other"
        self.assertEqual(client.reply_status(), "")
        client.current_channel = "#chat"
        client.cancel_reply()
        self.assertEqual(client.reply_status(), "")

    def test_the_reply_command_sends_the_tag_with_the_text(self):
        client = self.client()
        client.send_user_message_calls = []
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        seen = []

        async def handle(text, stamp):
            seen.append((text, client.take_reply_tags("#chat")))

        client.handle_user_input = handle
        asyncio.run(client.cmd_reply(["/reply", "sure", "thing"]))
        self.assertEqual(seen, [("sure thing", {"+draft/reply": "a1"})])

    def test_reply_to_nothing_says_so(self):
        client = self.client()
        asyncio.run(client.cmd_reply(["/reply", "hi"]))
        self.assertIn("nothing here to reply to", client.shown[0])

    def test_reply_alone_cancels(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        client.start_reply("#chat", client.find_message("#chat", msgid="a1"))
        asyncio.run(client.cmd_reply(["/reply"]))
        self.assertIsNone(client.pending_reply)

    def test_react_sends_a_tagmsg(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        asyncio.run(client.cmd_react(["/react", "👍"]))
        self.assertEqual(client.sent, [("TAGMSG #chat", {"+draft/react": "👍", "+draft/reply": "a1"})])

    def test_react_to_a_named_nick(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :one")
        self.live(client, "@msgid=a2 :amy!u@h PRIVMSG #chat :two")
        asyncio.run(client.cmd_react(["/react", "👍", "bob"]))
        self.assertEqual(client.sent[0][1]["+draft/reply"], "a1")

    def test_unreact_uses_the_other_tag(self):
        client = self.client()
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        asyncio.run(client.cmd_react(["/unreact", "👍"], remove=True))
        self.assertEqual(client.sent[0][1], {"+draft/unreact": "👍", "+draft/reply": "a1"})

    def test_react_needs_tag_support(self):
        client = self.client(tags=False)
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :hello")
        asyncio.run(client.cmd_react(["/react", "👍"]))
        self.assertEqual(client.sent, [])
        self.assertIn("does not pass on reactions", client.shown[0])

    def test_react_with_nothing_to_react_to(self):
        client = self.client()
        asyncio.run(client.cmd_react(["/react", "👍"]))
        self.assertEqual(client.sent, [])
        self.assertIn("No message to react to", client.shown[0])

    def test_a_reaction_arrives_as_a_line(self):
        client = self.client()
        self.live(client, "@msgid=a1 :me!u@h PRIVMSG #chat :hello")
        client.prtcl_TAGMSG(irctokens.tokenise("@+draft/react=👍;+draft/reply=a1 :bob!u@h TAGMSG #chat"))
        self.assertEqual(client.shown, ["* bob reacted 👍 to me: hello\n"])
        self.assertEqual(client.channel_messages["example.net"]["#chat"], ["* bob reacted 👍 to me: hello\n"])

    def test_a_reaction_taken_back(self):
        client = self.client()
        client.prtcl_TAGMSG(irctokens.tokenise("@+draft/unreact=👍;+draft/reply=zz :bob!u@h TAGMSG #chat"))
        self.assertEqual(client.shown, ["* bob took back 👍 from a message\n"])

    def test_a_reaction_in_a_tab_not_open_is_stored_not_drawn(self):
        client = self.client()
        client.current_channel = "bob"
        client.prtcl_TAGMSG(irctokens.tokenise("@+draft/react=👍;+draft/reply=zz :amy!u@h TAGMSG #chat"))
        self.assertEqual(client.shown, [])
        self.assertEqual(len(client.channel_messages["example.net"]["#chat"]), 1)

    def test_a_reaction_to_a_private_message_goes_to_that_chat(self):
        client = self.client()
        client.current_channel = "bob"
        client.prtcl_TAGMSG(irctokens.tokenise("@+draft/react=👍;+draft/reply=zz :bob!u@h TAGMSG me"))
        self.assertEqual(len(client.channel_messages["example.net"]["bob"]), 1)

    def test_ignored_users_reactions_are_dropped(self):
        client = self.client()
        client.is_ignored = lambda tokens: True
        client.prtcl_TAGMSG(irctokens.tokenise("@+draft/react=👍;+draft/reply=zz :bob!u@h TAGMSG #chat"))
        self.assertEqual(client.shown, [])

    # typing

    def test_typing_notices_are_listed_and_cleared_by_a_message(self):
        client = self.client()
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=active :bob!u@h TAGMSG #chat"))
        self.assertEqual(client.typing_label_text(), "bob is typing…")
        self.live(client, "@msgid=a1 :bob!u@h PRIVMSG #chat :done")
        self.assertEqual(client.typing_label_text(), "")

    def test_done_clears_it(self):
        client = self.client()
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=active :bob!u@h TAGMSG #chat"))
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=done :bob!u@h TAGMSG #chat"))
        self.assertEqual(client.typing_label_text(), "")

    def test_only_the_open_tab_shows_typing(self):
        client = self.client()
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=active :bob!u@h TAGMSG #other"))
        self.assertEqual(client.typing_label_text(), "")

    def test_typing_in_a_private_chat(self):
        client = self.client()
        client.current_channel = "bob"
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=active :bob!u@h TAGMSG me"))
        self.assertEqual(client.typing_label_text(), "bob is typing…")

    def test_our_own_typing_echo_is_not_shown(self):
        client = self.client()
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=active :me!u@h TAGMSG #chat"))
        self.assertEqual(client.typing_label_text(), "")

    def test_show_typing_off_hides_it(self):
        client = self.client()
        client.show_typing = False
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=active :bob!u@h TAGMSG #chat"))
        self.assertEqual(client.typing_label_text(), "")

    def test_typing_in_the_entry_box_is_announced(self):
        client = self.client()
        client.send_typing_actions = lambda actions: client.sent.extend(actions)
        client.entry_changed("h")
        self.assertEqual(client.sent, [("#chat", "active")])

    def test_a_slash_command_is_not_announced(self):
        client = self.client()
        client.send_typing_actions = lambda actions: client.sent.extend(actions)
        client.entry_changed("/join #x")
        self.assertEqual(client.sent, [])

    def test_send_typing_off_or_a_denied_tag_stays_silent(self):
        client = self.client()
        client.send_typing_actions = lambda actions: client.sent.extend(actions)
        client.send_typing = False
        client.entry_changed("h")
        client.send_typing = True
        client.isupport["CLIENTTAGDENY"] = "typing"
        client.entry_changed("hi")
        client.enabled_caps.discard("message-tags")
        client.isupport["CLIENTTAGDENY"] = ""
        client.entry_changed("hi there")
        self.assertEqual(client.sent, [])

    def test_nothing_is_announced_to_services_or_info_tabs(self):
        client = self.client()
        client.send_typing_actions = lambda actions: client.sent.extend(actions)
        for tab in ("NickServ", "!MENTIONS!", "*status"):
            client.current_channel = tab
            client.entry_changed("hello")
        self.assertEqual(client.sent, [])

    def test_sending_a_message_ends_the_typing(self):
        client = self.client()
        client.send_typing_actions = lambda actions: client.sent.extend(actions)
        client.entry_changed("h")
        client.typing_message_sent()
        client.entry_changed("")
        self.assertEqual(client.sent, [("#chat", "active")])

    def test_typing_state_is_dropped_on_a_new_connection(self):
        client = self.client()
        client.prtcl_TAGMSG(irctokens.tokenise("@+typing=active :bob!u@h TAGMSG #chat"))
        client.ircv3_reset()
        self.assertEqual(client.typing_label_text(), "")

    def test_the_commands_have_help_and_completion(self):
        from rudechat4.Components.rude_input_filters import COMMAND_LIST
        for name in ("reply", "react", "unreact", "scrollback", "chathistory"):
            self.assertIn(name, COMMAND_LIST)


if __name__ == "__main__":
    unittest.main()
