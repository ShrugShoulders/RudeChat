"""ZNC: syncing whatever Auto Join says, a refused login, /znc and /attach, *status warnings, importing networks
and the setup form. No network."""
import asyncio
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import irctokens

from settings_helper import save, temporary_settings
from test_capabilities import make_client, RudeChatClient

if RudeChatClient is not None:
    from rudechat4.Client.client_registration import Registration
    from rudechat4.Client.client_registration import RegistrationRefused
    from rudechat4.Client.client_znc import ZncLoginRefused
    from rudechat4.Util import config_store


class Reader:
    def __init__(self, lines):
        self.chunks = [("\r\n".join(lines) + "\r\n").encode()]

    async def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        await asyncio.sleep(3600)


def client_for_znc(**settings):
    client = make_client(znc_connection=True, znc_user="bob", znc_network="", use_auto_join=True,
                         use_nickserv_auth=False, **settings)
    client.nickname = "bob"
    client.server_name, client.server, client.port = "Home", "znc.example", 6697
    client.shown, client.tab, client.sent_lines = [], [], []
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.add_server_message = lambda text, in_view=False, into=client.tab: into.append(text)
    client.is_displayed = lambda: True

    async def send(line, tags=None):
        client.sent_lines.append(line)
        return True
    client.send_user_message = send
    return client


def status(client, text):
    client.znc_status_line(text)


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Sync(unittest.TestCase):
    HEAD = [":znc 001 bob :hi", ":znc 005 bob CHANTYPES=# :ok", ":znc 376 bob :end"]

    def sync(self, auto_join, lines):
        client = client_for_znc()
        client.use_auto_join = auto_join
        client.auto_join_channels = ["#elsewhere"]
        client.sasl_enabled = False
        replayed, sent = [], []

        async def privmsg(tokens, znc_privmsg=False):
            replayed.append(tokens.params[1])

        async def send(line, *args, **kwargs):
            sent.append(line)
        client.prtcl_PRIVMSG, client.send_message = privmsg, send
        for name in ("prtcl_005", "prtcl_376", "join_znc_channel", "bprtcl_topic", "prtcl_353", "prtcl_366",
                     "server_message_handler", "announce_connected"):
            setattr(client, name, lambda *a, **k: None)
        client.gui = SimpleNamespace(
            scroll_on_channel_click=lambda: None, text_field=SimpleNamespace(setPlaceholderText=lambda text: None),
            master=SimpleNamespace(chat_upload_file_action=SimpleNamespace(setEnabled=lambda on: None)))
        client.joined_channels = []
        client.decode_received = bytes.decode
        client.reader = Reader(self.HEAD + lines)
        registration = Registration(client)
        registration.SYNC_TIMEOUT, registration.MAX_WAIT_TIME = 0.05, 30
        asyncio.run(asyncio.wait_for(registration.run(), 5))
        return replayed, sent

    def test_a_line_between_two_channels_is_replayed_whatever_auto_join_says(self):
        lines = [":znc 332 bob #a :t", ":znc 366 bob #a :end", ":amy!u@h PRIVMSG #a :early",
                 ":znc 366 bob #b :end"]
        for auto_join in (True, False):
            replayed, sent = self.sync(auto_join, lines)
            self.assertEqual(replayed, ["early"])
            self.assertFalse([line for line in sent if line.startswith("JOIN")])

    def test_a_network_with_no_channels_finishes_without_waiting(self):
        self.assertEqual(self.sync(True, [])[0], [])   # The 5 second limit above fails a long wait

    def test_a_refused_login_says_what_to_check(self):
        with self.assertRaises(ZncLoginRefused) as raised:
            self.sync(True, [":irc.znc.in 464 bob :Invalid Password"])
        self.assertIn("ZNC Username", str(raised.exception))
        self.assertIn("/connect Home", str(raised.exception))

    def test_a_wrong_server_password_ban_and_bad_nickname_are_refused_not_retried(self):
        for line, word in ((":irc 464 bob :Password incorrect", "464"), (":irc 465 bob :You are banned", "465"),
                           (":irc 432 bob :Erroneous Nickname", "432")):
            client = client_for_znc()
            client.znc_connection = False
            with self.assertRaises(RegistrationRefused) as raised:
                asyncio.run(Registration(client).handle(irctokens.tokenise(line), line))
            self.assertIn(word, str(raised.exception))
            self.assertIn("/connect Home", str(raised.exception))

    def test_a_closed_link_may_still_be_retried(self):
        client = client_for_znc()
        client.znc_connection = False
        line = "ERROR :Closing Link: Throttled"
        with self.assertRaises(ConnectionError) as raised:
            asyncio.run(Registration(client).handle(irctokens.tokenise(line), line))
        self.assertNotIsInstance(raised.exception, RegistrationRefused)


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Reconnect(unittest.TestCase):
    def test_a_refused_login_is_not_retried(self):
        self.assert_not_retried(ZncLoginRefused("no"))

    def test_a_refused_password_ban_or_nickname_is_not_retried(self):
        self.assert_not_retried(RegistrationRefused("Registration failed (464): Password incorrect"))

    def assert_not_retried(self, error):
        client = client_for_znc()
        client.disconnect_requested = client.reconnecting = False
        client.gui = SimpleNamespace(irc_client=None)
        attempts = []

        async def connect(config_file):
            attempts.append(config_file)
            raise error

        async def nothing():
            pass

        client.connect, client.shutdown_connection = connect, nothing
        client.reset_state = lambda: None
        real_sleep = asyncio.sleep

        async def run():
            asyncio.sleep = lambda seconds: real_sleep(0)
            try:
                return await client.reconnect("Home")
            finally:
                asyncio.sleep = real_sleep

        self.assertFalse(asyncio.run(run()))
        self.assertEqual(attempts, ["Home"])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Commands(unittest.TestCase):
    def run_command(self, client, text):
        asyncio.run(client.command_parser(text))

    def test_znc_goes_to_status_or_a_module(self):
        client = client_for_znc()
        self.run_command(client, "/znc AddServer irc.example.org +6697 hunter2")
        self.run_command(client, "/znc *playback Clear #a")
        self.assertEqual(client.sent_lines, ["PRIVMSG *status :AddServer irc.example.org +6697 hunter2",
                                             "PRIVMSG *playback :Clear #a"])
        self.assertNotIn("hunter2", "".join(client.shown))

    def test_znc_needs_a_znc_connection(self):
        client = client_for_znc()
        client.znc_connection = False
        self.run_command(client, "/znc ListNetworks")
        self.assertEqual(client.sent_lines, [])

    def test_attach_joins_and_forgets_that_it_was_detached(self):
        client = client_for_znc()
        client.detached_channels = ["#A", "#b"]
        joined = []

        async def join(channel, key=None):
            joined.append(channel)
            return True
        client.join_channel = join
        self.run_command(client, "/attach #a")
        self.assertEqual((joined, client.detached_channels), (["#a"], ["#b"]))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Warnings(unittest.TestCase):
    def test_lines_that_mean_nothing_will_work_are_explained(self):
        for line, advice in (("You are currently disconnected from IRC. Use 'connect' to reconnect.", "/znc Connect"),
                             ("Network libra doesn't exist.", "/znc ListNetworks"),
                             ("You have no networks configured. Use /znc AddNetwork <network> to add one.", "AddServer"),
                             ("Cannot connect to IRC (Connection refused). Retrying...", "still connected to ZNC")):
            client = client_for_znc()
            status(client, line)
            self.assertIn(advice, "".join(client.shown), line)
            self.assertEqual(client.shown, client.tab)

    def test_other_lines_are_left_alone(self):
        client = client_for_znc()
        status(client, "Connected!")
        self.assertEqual(client.shown, [])

    def test_a_status_notice_is_read_and_one_from_a_user_is_not(self):
        client = client_for_znc()
        client.statusmsg, client.current_channel, client.channel_messages = "", None, {}
        client.gui.popped_out_channels = {}
        client.prtcl_NOTICE(irctokens.tokenise(
            ":*status!znc@znc.in NOTICE bob :Selecting network libera. To see list of all configured networks"))
        self.assertEqual(client.znc_selected_network, "libera")
        client.prtcl_NOTICE(irctokens.tokenise(":eve!u@h NOTICE bob :Selecting network evil. x"))
        self.assertEqual(client.znc_selected_network, "libera")


TABLE = """+-----------------+--------+--------------------+------+----------+
| Network         | On IRC | IRC Server         | IRC User | Channels |
+-----------------+--------+--------------------+------+----------+
| libera          | Yes    | copper.libera.chat | a!b@c | 6        |
| GirlKissingTIps | Yes    | girlkissing.tips   | a!b@c | 0        |
+-----------------+--------+--------------------+------+----------+"""


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Import(unittest.TestCase):
    ENTRY = ("[IRC]\nserver_name = Home\nserver = znc.example\nport = 6697\nnickname = bob\n"
             "znc_connection = True\nznc_user = bob\nznc_password = pw\nznc_network = {}\n")

    def setUp(self):
        temporary_settings(self)

    def import_table(self, network="libera", selected=None, table=TABLE):
        save("Home", self.ENTRY.format(network))
        client = client_for_znc()
        client.config, client.znc_network, client.znc_selected_network = "Home", network, selected
        client.applied = []
        client.gui.apply_server_settings = lambda: client.applied.append(True)

        async def run():
            await client.cmd_znc(["znc", "import"])
            for line in table.splitlines():
                status(client, line)
        asyncio.run(run())
        self.assertEqual(client.sent_lines, ["PRIVMSG *status :ListNetworks"])
        return client

    def networks(self):
        return {name: config_store.read_server_settings(name).get("IRC", "znc_network")
                for name in config_store.server_names()}

    def test_each_other_network_gets_a_copy_of_the_entry(self):
        client = self.import_table()
        self.assertEqual(self.networks(), {"Home": "libera", "GirlKissingTIps": "GirlKissingTIps"})
        copy = config_store.read_server_settings("GirlKissingTIps")
        self.assertEqual((copy.get("IRC", "server_name"), copy.get("IRC", "znc_password")), ("GirlKissingTIps", "pw"))
        self.assertEqual(client.applied, [True])

    def test_a_copy_does_not_take_the_other_networks_channels(self):
        self.ENTRY = self.ENTRY + "auto_join_channels = #only-on-libera\n"
        self.import_table()
        self.assertEqual(config_store.read_server_settings("GirlKissingTIps").get("IRC", "auto_join_channels"), "")

    def test_saving_settings_does_not_join_the_list_on_a_bouncer(self):
        for znc, use_auto_join, expected in ((True, True, []), (False, False, []), (False, True, ["#a"])):
            client = client_for_znc()
            client.znc_connection, client.use_auto_join = znc, use_auto_join
            client.auto_join_channels, client.joined_channels = ["#a"], []
            joined = []

            async def join(channel, key=None):
                joined.append(channel)
            client.join_channel, client.start_who_task = join, lambda: None

            async def run():
                client.loop = asyncio.get_running_loop()
                client.join_new_channels()
                await asyncio.sleep(0.01)
            asyncio.run(run())
            self.assertEqual(joined, expected, (znc, use_auto_join))

    def test_importing_again_adds_nothing(self):
        self.import_table()
        client = self.import_table()
        self.assertEqual(len(config_store.server_names()), 2)
        self.assertEqual(client.applied, [])

    def test_a_blank_network_is_filled_with_the_one_znc_picked(self):
        self.import_table(network="", selected="libera")
        self.assertEqual(self.networks(), {"Home": "libera", "GirlKissingTIps": "GirlKissingTIps"})

    def test_a_blank_network_that_cannot_be_told_is_reported(self):
        client = self.import_table(network="")
        self.assertEqual(self.networks()["Home"], "")
        self.assertIn("still has no ZNC Network", "".join(client.shown))

    def test_a_name_already_taken_gets_a_suffix(self):
        save("libera", "[IRC]\nserver_name = libera\nserver = irc.libera.chat\n")
        self.import_table(network="GirlKissingTIps")
        self.assertEqual(self.networks()["libera-znc"], "libera")


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Form(unittest.TestCase):
    def test_ticking_znc_greys_out_auto_join(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QWidget
        from rudechat4.GUI.rude_config_server import RudeConfigServer
        app = QApplication.instance() or QApplication([])
        temporary_settings(self)
        save("Home", "[IRC]\nserver_name = Home\nuse_auto_join = True\nznc_connection = False\n")
        parent = QWidget()
        form = RudeConfigServer(parent, "Home", lambda: None)
        auto_join = form.entries[("IRC", "use_auto_join")]
        self.assertTrue(auto_join.isEnabled())
        form.entries[("IRC", "znc_connection")].setChecked(True)
        self.assertFalse(auto_join.isEnabled())
        self.assertFalse(form.entries[("IRC", "auto_join_channels")].isEnabled())
        self.assertTrue(auto_join.isChecked())   # Greyed out, not changed
        form.entries[("IRC", "znc_connection")].setChecked(False)
        self.assertTrue(auto_join.isEnabled())


if __name__ == "__main__":
    unittest.main()
