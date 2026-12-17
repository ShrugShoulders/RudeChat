"""/msg and /query never turn a channel into a private chat."""
import asyncio
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class MessagingAChannel(unittest.TestCase):
    def run_command(self, command):
        client = make_client(server="irc.example", joined_channels=["#python"], current_channel="#python")
        client.statusmsg = "@+"
        client.gui = mock.Mock()
        client.channel_messages, client.dm_list, client.use_time_stamp = {}, [], False
        client.ansi_color_nickname = str
        sent, self.opened = [], []

        async def send(line):
            sent.append(line)
            return True

        client.send_user_message = send
        client.register_user_activity = mock.AsyncMock()
        client.local_echo = lambda: True
        client.open_dm = self.opened.append
        client.show_text = lambda message, store=True: None
        client.log_message = lambda *args, **kwargs: None
        asyncio.run(client.command_parser(command))
        self.sent = sent
        return client.channel_messages.get("irc.example", {})

    def test_another_spelling_of_a_joined_channel_uses_its_history(self):
        for target in ("#Python", "@#python"):
            with self.subTest(target=target):
                self.assertEqual(list(self.run_command(f"/msg {target} hi")), ["#python"])
                self.assertEqual(self.opened, [])
                self.assertEqual(self.sent, [f"PRIVMSG {target} :hi"])

    def test_a_channel_we_are_not_in_gets_no_history_or_chat(self):
        self.assertEqual(self.run_command("/msg #other hi"), {})
        self.assertEqual(self.opened, [])
        self.assertEqual(self.sent, ["PRIVMSG #other :hi"])

    def test_a_nickname_still_opens_a_chat(self):
        self.run_command("/msg bob hi")
        self.assertEqual(self.opened, ["bob"])

    def test_query_refuses_a_channel(self):
        self.run_command("/query #other hi")
        self.assertEqual((self.opened, self.sent), ([], []))


if __name__ == "__main__":
    unittest.main()
