"""Check that a private chat has one tab, whatever capitalisation of the nick is used.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

import test_commands
from test_capabilities import RudeChatClient


class Loop:
    """Stands in for the event loop: saving the DM list needs no real scheduling here."""
    def create_task(self, coroutine):
        coroutine.close()


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class DmNames(test_commands.CommandTest):
    def client(self, **settings):
        client = super().client(**settings)
        client.nickname = "rude"
        client.casemapping = "rfc1459"
        client.chantypes = ["#", "&"]
        client.statusmsg = ""
        client.use_time_stamp = False
        client.dm_list = []
        client.joined_channels = ["#x"]
        client.cap_who_for_chan = []
        client.highlighted_channels = {}
        client.loop = Loop()
        client.sent_messages = []
        client.update_gui_channel_list = lambda: None
        client.ansi_color_nickname = lambda nick: nick
        client.color_message_mentions = lambda target, text: text

        async def save_dm_list():
            pass

        async def send_user_message(message):
            client.sent_messages.append(message)
            return True

        client.save_dm_list = save_dm_list
        client.send_user_message = send_user_message
        return client

    def test_an_open_tab_keeps_its_name(self):
        client = self.client()
        client.dm_list = ["nickserv"]
        client.joined_channels.append("nickserv")
        self.assertEqual(client.dm_name("NickServ"), "nickserv")
        self.assertEqual(client.dm_name("NICKSERV"), "nickserv")

    def test_a_new_nick_is_used_as_given(self):
        client = self.client()
        self.assertEqual(client.dm_name("NickServ"), "NickServ")

    def test_channels_and_empty_names_are_returned_as_given(self):
        client = self.client()
        client.joined_channels.append("#Chan")
        self.assertEqual(client.dm_name("#chan"), "#chan")
        self.assertEqual(client.dm_name(""), "")
        self.assertIsNone(client.dm_name(None))

    def test_brackets_follow_the_servers_case_mapping(self):
        client = self.client()
        client.dm_list = ["Nick[A]"]
        self.assertEqual(client.dm_name("nick{a}"), "Nick[A]")

    def test_msg_then_the_reply_make_one_tab(self):
        client = self.client()
        self.run_command(client, "/msg nickserv identify hunter2")
        self.assertEqual(client.joined_channels, ["#x", "nickserv"])
        seen = []

        async def prepare_direct_message(sender, target, message, timestamp, mode_symbol, znc_privmsg, when=None):
            seen.append((sender, target))

        async def notify_user_if_mentioned(*args, **kwargs):
            pass

        client.prepare_direct_message = prepare_direct_message
        client.notify_user_if_mentioned = notify_user_if_mentioned
        client.should_ignore_sender = lambda mask: False
        client.get_user_mode = lambda sender, target: None
        client.replace_emojis = client.replace_incoming_emojis = lambda text: text
        client.green_texter = lambda text: text
        client.is_ctcp_command = lambda text: False
        client.auto_whois = False
        asyncio.run(client.prtcl_PRIVMSG(irctokens.tokenise(":NickServ!NickServ@services. PRIVMSG rude :You are now identified")))
        self.assertEqual(seen, [("nickserv", "rude")])

    def test_msg_in_another_case_uses_the_open_tab(self):
        client = self.client()
        self.run_command(client, "/msg bob hi")
        self.run_command(client, "/msg Bob again")
        self.assertEqual(client.dm_list, ["bob"])
        self.assertEqual(client.joined_channels, ["#x", "bob"])
        self.assertEqual(list(client.channel_messages[client.server]), ["bob"])
        self.assertEqual(len(client.channel_messages[client.server]["bob"]), 2)

    def test_query_in_another_case_says_the_chat_is_open(self):
        client = self.client()
        client.dm_list = ["nickserv"]
        client.joined_channels.append("nickserv")
        asyncio.run(client.cmd_query(["/query", "NickServ"], "[12:00:00] "))
        self.assertEqual(client.joined_channels, ["#x", "nickserv"])
        self.assertIn("already have a DM open with nickserv", client.shown[0])

    def test_opening_a_chat_in_another_case_adds_no_second_entry(self):
        client = self.client()
        client.open_dm("nickserv")
        client.open_dm("NickServ")
        self.assertEqual(client.dm_list, ["nickserv"])
        self.assertEqual(client.joined_channels, ["#x", "nickserv"])

    def test_a_received_action_uses_the_open_tab(self):
        client = self.client()
        client.open_dm("nickserv")
        client.gui = type("Gui", (), {"irc_client": client, "popped_out_channels": {}, "pop_out_windows": {},
                                      "channel_selector_list": type("L", (), {"count": lambda self: 0})()})()
        client.log_message = lambda *args, **kwargs: None
        asyncio.run(client.handle_action_ctcp("[12:00:00] ", "NickServ", "rude", "waves"))
        self.assertEqual(list(client.channel_messages[client.server]), ["nickserv"])
        self.assertEqual(client.dm_list, ["nickserv"])


if __name__ == "__main__":
    unittest.main()
