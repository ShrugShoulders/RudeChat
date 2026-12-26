"""Check channel keys and the connection password. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

from test_capabilities import make_client, RudeChatClient
from rudechat4.Client.rude_ircutil import split_channel_key


class SplitKey(unittest.TestCase):
    def test_plain_channel_has_no_key(self):
        self.assertEqual(split_channel_key("#rude"), ("#rude", None))

    def test_key_follows_a_space(self):
        self.assertEqual(split_channel_key("#secret  hunter2 "), ("#secret", "hunter2"))

    def test_blank_entry(self):
        self.assertEqual(split_channel_key(""), ("", None))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ChannelKeys(unittest.TestCase):
    def client(self):
        client = make_client()
        client.is_connected = True
        client.joined_channels = []
        client.channel_messages = {}
        client.server = "irc.example.net"
        client.channellen = 0
        client.chan_limit = 0
        client.channel_keys = {}
        client.pending_join_keys = {}
        client.switch_on_join = set()
        client.update_gui_channel_list = lambda: None
        return client

    def test_join_sends_the_key(self):
        client = self.client()
        asyncio.run(client.join_channel("#secret", "hunter2"))
        self.assertEqual(client.sent, ["JOIN #secret hunter2"])

    def test_join_without_a_key(self):
        client = self.client()
        asyncio.run(client.join_channel("#open"))
        self.assertEqual(client.sent, ["JOIN #open"])

    def test_key_is_remembered_for_a_rejoin(self):
        client = self.client()
        asyncio.run(client.join_channel("#Secret", "hunter2"))
        self.assertEqual(client.channel_keys, {})  # Not until the server lets us in.
        client.confirm_join_key("#Secret")  # What our own JOIN does.
        client.joined_channels.clear()
        asyncio.run(client.join_channel("#secret"))
        self.assertEqual(client.sent, ["JOIN #Secret hunter2", "JOIN #secret hunter2"])

    def test_join_command_takes_a_key(self):
        client = self.client()
        client.current_channel = ""
        client.cap_who_for_chan = []
        client.send_who = lambda channel: asyncio.sleep(0)
        client.gui.highlight_who_channels = lambda: None
        client.gui.update_channel_label = lambda: None
        asyncio.run(client._run_command("/join #secret hunter2"))
        self.assertEqual(client.sent, ["JOIN #secret hunter2"])

    def test_join_command_rejects_extra_words(self):
        client = self.client()
        shown = []
        client.show_text = lambda text, store=True: shown.append(text)
        asyncio.run(client._run_command("/join #a b c"))
        self.assertEqual(client.sent, [])
        self.assertEqual(shown, ["Usage: /join <channel> [key]\n"])

    def test_refused_key_is_forgotten(self):
        import irctokens
        client = self.client()
        asyncio.run(client.join_channel("#secret", "wrong"))
        client.m_prtcl_ChannelJoinUnable(irctokens.tokenise(":s 475 rude #secret :Cannot join channel (+k)"))
        self.assertEqual(client.channel_keys, {})
        self.assertEqual(client.joined_channels, [])

    def test_key_stays_out_of_the_log(self):
        self.assertEqual(RudeChatClient.hide_channel_key("JOIN #secret hunter2"), "JOIN #secret <hidden>")
        self.assertEqual(RudeChatClient.hide_channel_key("JOIN #open"), "JOIN #open")
        self.assertEqual(RudeChatClient.hide_channel_key("PRIVMSG #a :JOIN x y"), "PRIVMSG #a :JOIN x y")


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ConnectionPassword(unittest.TestCase):
    def connect(self, **settings):
        defaults = dict(ssl_enabled=False, ignore_cert=False, server="irc.example.net", port=6667,
                        server_password=None, znc_password=None)
        client = make_client(**{**defaults, **settings})
        client.show_text = lambda text, store=True: None
        client.sasl_cert_loaded = False
        client.writer = None

        async def close_connection():
            pass

        client.close_connection = close_connection

        async def fake_open(*args, **kwargs):
            return object(), object()

        original = asyncio.open_connection
        asyncio.open_connection = fake_open
        try:
            asyncio.run(client.connect_to_server("unused.rudeserver"))
        finally:
            asyncio.open_connection = original
        # Without TLS the password waits for the capability list, so nothing has left yet.
        self.assertEqual(client.sent, [])
        line, client.held_pass = client.held_pass, None
        return [line] if line else []

    def test_server_password_is_sent(self):
        self.assertEqual(self.connect(server_password="s3cret"), ["PASS s3cret"])

    def test_a_password_with_a_space_or_a_leading_colon_is_the_trailing_parameter(self):
        self.assertEqual(self.connect(server_password="my pass"), ["PASS :my pass"])
        self.assertEqual(self.connect(server_password=":odd"), ["PASS ::odd"])
        self.assertEqual(self.connect(znc_connection=True, znc_user="bob", znc_network="libera", znc_password="a b"),
                         ["PASS :bob/libera:a b"])

    def test_no_password_sends_nothing(self):
        self.assertEqual(self.connect(), [])
        self.assertEqual(self.connect(server_password=""), [])

    def test_znc_password_wins_on_a_znc_connection(self):
        self.assertEqual(self.connect(znc_connection=True, znc_password="zpass", server_password="s3cret"),
                         ["PASS zpass"])

    def test_server_password_is_ignored_when_znc_has_none(self):
        self.assertEqual(self.connect(znc_connection=True, znc_password=""), [])


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class SecretsStayOutOfTheLog(unittest.TestCase):
    hide = staticmethod(lambda line: RudeChatClient.hide_secrets(line))

    def test_nickserv_password(self):
        self.assertEqual(self.hide("PRIVMSG NickServ :IDENTIFY hunter2"), "PRIVMSG NickServ :<hidden>")

    def test_services_in_any_case_and_form(self):
        for line in ("PRIVMSG nickserv :id hunter2", "NOTICE NICKSERV :identify bob hunter2",
                     "PRIVMSG NickServ@services.example.net :IDENTIFY hunter2",
                     "PRIVMSG ChanServ :REGISTER #c hunter2", "PRIVMSG AuthServ :AUTH bob hunter2"):
            self.assertNotIn("hunter2", self.hide(line), line)

    def test_znc_module_password(self):
        self.assertEqual(self.hide("PRIVMSG *controlpanel :Set Password bob hunter2"),
                         "PRIVMSG *controlpanel :<hidden>")

    def test_service_commands_sent_as_raw_commands(self):
        for line in ("NS IDENTIFY hunter2", "NICKSERV IDENTIFY hunter2", "CS OP #c", "IDENTIFY hunter2"):
            self.assertNotIn("hunter2", self.hide(line), line)

    def test_channel_key_set_by_mode(self):
        self.assertEqual(self.hide("MODE #c +k hunter2"), "MODE #c +k <hidden>")
        self.assertEqual(self.hide("MODE #c +ntk hunter2"), "MODE #c +ntk <hidden>")
        self.assertEqual(self.hide("MODE #c -k hunter2"), "MODE #c -k <hidden>")
        self.assertEqual(self.hide("MODE #c +kl hunter2 50"), "MODE #c +kl <hidden>")

    def test_the_older_cases_still_hold(self):
        self.assertEqual(self.hide("PASS hunter2"), "PASS <hidden>")
        self.assertEqual(self.hide("OPER bob hunter2"), "OPER <hidden>")
        self.assertEqual(self.hide("oper bob hunter2"), "oper <hidden>")
        self.assertEqual(self.hide("JOIN #secret hunter2"), "JOIN #secret <hidden>")
        self.assertEqual(self.hide("AUTHENTICATE c2VjcmV0"), "AUTHENTICATE <hidden>")
        self.assertEqual(self.hide("AUTHENTICATE PLAIN"), "AUTHENTICATE PLAIN")

    def test_ordinary_lines_are_logged_whole(self):
        for line in ("PRIVMSG #chat :identify yourself", "PRIVMSG bob :hello", "NOTICE bob :hi there",
                     "MODE #c +o bob", "MODE #c +l 50", "MODE rude +iw", "MODE #c +b *!*@host",
                     "JOIN #open", "WHO #c", "NICK bob", "PING srv", "PRIVMSG NickServ"):
            self.assertEqual(self.hide(line), line)

    def test_a_chat_with_a_nick_that_looks_like_a_service_name_is_not_hidden(self):
        self.assertEqual(self.hide("PRIVMSG nickserver :hi"), "PRIVMSG nickserver :hi")

    def test_send_message_logs_the_hidden_form(self):
        import logging
        client = make_client()
        client.log_on = True
        client.writer = None
        with self.assertLogs(level="DEBUG") as logs:
            asyncio.run(RudeChatClient.send_message(client, "PRIVMSG NickServ :IDENTIFY hunter2"))
        self.assertNotIn("hunter2", "\n".join(logs.output))
        self.assertIn("PRIVMSG NickServ :<hidden>", "\n".join(logs.output))


class OneLine(unittest.TestCase):
    def test_a_line_break_in_a_line_cannot_start_another_command(self):
        from test_capabilities import make_client, RudeChatClient
        client = make_client()
        client.log_on = False
        written = []

        class Writer:
            def write(self, data):
                written.append(data)

            async def drain(self):
                pass

            def is_closing(self):
                return False

        client.writer = Writer()
        asyncio.run(RudeChatClient.send_message(client, "PRIVMSG #a :hi\r\nQUIT :bye\x00"))
        self.assertEqual(written, [b"PRIVMSG #a :hi  QUIT :bye\r\n"])
