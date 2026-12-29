"""Check that commands send their text exactly as typed, runs of spaces and tabs included.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

from rudechat4.Client.rude_ircutil import CommandWords, text_after
from test_capabilities import make_client as base_client, RudeChatClient


class Words(unittest.TestCase):
    def test_it_is_a_list_of_the_words(self):
        args = CommandWords("msg bob   hello  there")
        self.assertEqual(list(args), ["msg", "bob", "hello", "there"])
        self.assertEqual(args[1], "bob")
        self.assertEqual(len(args), 4)

    def test_text_after_keeps_the_spacing(self):
        args = CommandWords("msg   bob   a    b\t\tc")
        self.assertEqual(text_after(args, 2), "a    b\t\tc")
        self.assertEqual(text_after(args, 1), "bob   a    b\t\tc")

    def test_leading_and_trailing_space_is_dropped(self):
        self.assertEqual(text_after(CommandWords("me    waves   "), 1), "waves")

    def test_too_few_words_gives_nothing(self):
        self.assertEqual(text_after(CommandWords("me"), 1), "")
        self.assertEqual(text_after(CommandWords("msg bob"), 5), "")

    def test_a_plain_list_still_works(self):
        self.assertEqual(text_after(["/me", "waves", "hello"], 1), "waves hello")

    def test_a_slice_is_a_plain_list(self):
        self.assertEqual(CommandWords("a b c")[1:], ["b", "c"])


def make_client():
    client = base_client()
    client.nickname = "rude"
    client.casemapping = "rfc1459"
    client.chantypes = ["#"]
    client.server = "irc.example.net"
    client.channel_messages = {}
    client.joined_channels = ["#x", "bob"]
    client.dm_list = ["bob"]
    client.current_channel = "#x"
    client.mode_values = ["@", "+"]
    client.use_time_stamp = False
    client.use_logging = False
    client.shown = []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.ansi_color_nickname = lambda nick: nick
    client.color_message_mentions = lambda channel, message: message
    client.get_user_mode = lambda *args: []
    client.get_mode_symbol = lambda modes: ""
    client.echoes_here = lambda channel: False
    client.is_info_tab = lambda name: False
    client.log_message = lambda *args, **kwargs: None
    client.query_msg_handler = lambda *args: None
    client.away = []
    client.quit_message = []
    client.gui.send_away_to_clients = lambda away_message=None: client.away.append(away_message)
    client.gui.update_channel_label = lambda: None
    client.gui.client_shutdown = lambda message=None: client.quit_message.append(message)

    async def send_user_message(message):
        client.sent.append(message)
        return True
    client.send_user_message = send_user_message
    client.send_message = send_user_message

    async def noop(*args, **kwargs):
        pass
    client.register_user_activity = noop
    client.append_to_channel_history = noop
    client.leave_channel = lambda channel, reason: client.sent.append(("PART", channel, reason)) or noop()
    return client


def run(command):
    client = make_client()
    asyncio.run(client._run_command(command))
    return client


SPACED = "a    b\t\tc"


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class CommandsKeepSpacing(unittest.TestCase):
    def test_msg(self):
        self.assertEqual(run(f"/msg bob   {SPACED}").sent, [f"PRIVMSG bob :{SPACED}"])

    def test_me(self):
        self.assertEqual(run(f"/me    {SPACED}").sent, [f"PRIVMSG #x :\x01ACTION {SPACED}\x01"])

    def test_notice(self):
        self.assertEqual(run(f"/notice bob  {SPACED}").sent, [f"NOTICE bob :{SPACED}"])

    def test_query_text(self):
        self.assertEqual(run(f"/query bob   {SPACED}").sent, [f"PRIVMSG bob :{SPACED}"])

    def test_topic(self):
        self.assertEqual(run(f"/topic   {SPACED}").sent, [f"TOPIC #x :{SPACED}"])

    def test_part_reason(self):
        self.assertEqual(run(f"/part #x   {SPACED}").sent, [("PART", "#x", SPACED)])

    def test_kick_reason(self):
        self.assertEqual(run(f"/kick bob #x   {SPACED}").sent, [f"KICK #x bob :{SPACED}"])

    def test_kickban_reason_with_a_channel(self):
        client = run(f"/kickban bob #x   {SPACED}")
        self.assertEqual(client.sent[-1], f"KICK #x bob :{SPACED}")

    def test_kickban_reason_without_a_channel(self):
        client = run(f"/kickban bob   {SPACED}")
        self.assertEqual(client.sent[-1], f"KICK #x bob :{SPACED}")

    def test_kickban_without_a_reason(self):
        self.assertEqual(run("/kickban bob #x").sent[-1], "KICK #x bob")

    def test_away(self):
        self.assertEqual(run(f"/away   {SPACED}").away, [SPACED])

    def test_quit(self):
        self.assertEqual(run(f"/quit  {SPACED}").quit_message, [SPACED])

    def test_quote(self):
        self.assertEqual(run(f"/quote PRIVMSG bob :{SPACED}").sent[0], f"PRIVMSG bob :{SPACED}")

    def test_broadcast(self):
        client = make_client()
        client.append_to_channel_history = lambda *args, **kwargs: asyncio.sleep(0)
        client.gui.popped_out_channels = {}
        client.log_message = lambda *args, **kwargs: None
        asyncio.run(client._run_command(f"/broadcast #x,#y   {SPACED}"))
        self.assertEqual(client.sent, [f"PRIVMSG #x :{SPACED}", f"PRIVMSG #y :{SPACED}"])

    def test_mock_keeps_its_gaps(self):
        sent = run("/mock a     b").sent[0]
        self.assertIn("     ", sent)

    def test_plain_commands_still_work(self):
        self.assertEqual(run("/msg bob hello there").sent, ["PRIVMSG bob :hello there"])
        self.assertEqual(run("/topic").sent, ["TOPIC #x"])
        self.assertEqual(run("/kick bob #x").sent, ["KICK #x bob"])

    def test_invite_and_notice_end_without_a_stray_newline(self):
        self.assertEqual(run("/invite bob #x").sent, ["INVITE bob #x"])
        self.assertEqual(run("/notice bob hi").sent, ["NOTICE bob :hi"])

    def test_a_command_with_no_text_is_still_refused(self):
        client = run("/msg bob")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.shown, ["Usage: /msg <nickname> <message>\n"])


if __name__ == "__main__":
    unittest.main()
