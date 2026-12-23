"""ZNC: a Client ID in the login, the state poll, connecting every network, /znc on and noticing a ZNC.
No network and no window."""
import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from settings_helper import save, temporary_settings
from test_capabilities import make_client, RudeChatClient
from test_znc import client_for_znc, status, TABLE

if RudeChatClient is not None:
    from rudechat4.Client.client_znc import ZncLoginRefused
    from rudechat4.Util import config_store

CHANS = """+-------+----------+----------+-----------+--------+-------+-------+-------+---+---+
| Index | Name     | Status   | In config | Buffer | Clear | Modes | Users | @ | + |
+-------+----------+----------+-----------+--------+-------+-------+-------+---+---+
| 1     | #joined  | Joined   | yes       | 50     |       |       | 20    | 1 | 0 |
| 2     | @#quiet  | Detached | yes       | 50     |       |       | 5     | 1 | 0 |
| 3     | #off     | Disabled |           | 50     |       |       | 0     | 0 | 0 |
+-------+----------+----------+-----------+--------+-------+-------+-------+---+---+
Total: 3, Joined: 1, Detached: 1, Disabled: 1"""

NETWORKS = """+--------+--------+------------+----------+----------+
| Network | On IRC | IRC Server | IRC User | Channels |
+--------+--------+------------+----------+----------+
| libera | No     |            |          |          |
| other  | Yes    | irc.other  | a!b@c    | 2        |
+--------+--------+------------+----------+----------+"""


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ClientId(unittest.TestCase):
    def login(self, password="secret", user="amy", network="", client_id=""):
        client = make_client()
        client.znc_password, client.znc_user, client.znc_network, client.znc_client_id = password, user, network, client_id
        return client.znc_login()

    def test_the_id_goes_after_the_user_and_before_the_network(self):
        self.assertEqual(self.login(client_id="laptop"), "amy@laptop:secret")
        self.assertEqual(self.login(client_id="laptop", network="libera"), "amy@laptop/libera:secret")

    def test_without_an_id_nothing_changes(self):
        self.assertEqual(self.login(), "secret")
        self.assertEqual(self.login(network="libera"), "amy/libera:secret")

    def test_a_password_that_already_names_the_user_and_id_is_not_prefixed_twice(self):
        for password in ("amy:secret", "amy@old:secret", "amy@old/net:secret"):
            self.assertEqual(self.login(password, client_id="laptop", network="libera"), "amy@laptop/libera:secret")

    def test_an_id_ZNC_would_not_take_is_refused_and_not_sent(self):
        for bad in ("my laptop", "a/b", "a@b", "a:b"):
            with self.assertRaises(ZncLoginRefused):
                self.login(client_id=bad)

    def test_the_setting_is_read_and_editable(self):
        from rudechat4.GUI.rude_config_server import RudeConfigServer
        self.assertIn("znc_client_id", [row[0] for row in RudeChatClient._CONNECT_SETTINGS])
        self.assertIn("znc_client_id", dict(RudeConfigServer.GROUPS)["ZNC"])
        self.assertEqual(RudeConfigServer.DEPENDENCIES["znc_client_id"], "znc_connection")


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Poll(unittest.TestCase):
    def poll(self, *tables, network="libera"):
        client = client_for_znc()
        client.znc_network = network
        client.sent = []

        async def send(line, *args, **kwargs):
            client.sent.append(line)
            return True
        client.send_message = send
        asyncio.run(client.znc_poll())
        swallowed = []
        for table in tables:
            for line in table.splitlines():
                swallowed.append(client.znc_status_line(line))
        return client, swallowed

    def test_it_asks_for_the_networks_and_the_channels(self):
        client, _ = self.poll()
        self.assertEqual(client.sent, ["PRIVMSG *status :ListNetworks", "PRIVMSG *status :ListChans"])

    def test_the_answer_sets_the_state_and_is_not_shown(self):
        client, swallowed = self.poll(NETWORKS, CHANS)
        self.assertFalse(client.znc_on_irc)  # libera: No
        self.assertEqual(client.detached_channels, ["#quiet"])
        self.assertTrue(all(swallowed), swallowed)
        self.assertIsNone(client._znc_poll)

    def test_the_network_is_found_by_the_login_or_by_the_one_ZNC_picked(self):
        client, _ = self.poll(NETWORKS, CHANS, network="other")
        self.assertTrue(client.znc_on_irc)
        client, _ = self.poll(NETWORKS, CHANS, network="")
        self.assertIsNone(client.znc_on_irc)  # Two networks, none named: not known
        client = client_for_znc()
        client.znc_network, client.znc_selected_network = "", "other"
        client._znc_poll = {"expires": time.monotonic() + 5, "table": {"borders": 0, "rows": []},
                            "networks": False, "channels": False, "summary": False}
        for line in NETWORKS.splitlines():
            client.znc_status_line(line)
        self.assertTrue(client.znc_on_irc)

    def test_an_account_with_one_network_names_it_without_help(self):
        one = NETWORKS.replace("| other  | Yes    | irc.other  | a!b@c    | 2        |\n", "")
        client, _ = self.poll(one, CHANS, network="")
        self.assertFalse(client.znc_on_irc)

    def test_no_channels_clears_the_detached_list(self):
        client = client_for_znc()
        client.detached_channels = ["#old"]
        client._znc_poll = {"expires": time.monotonic() + 5, "table": {"borders": 0, "rows": []},
                            "networks": True, "channels": False, "summary": False}
        self.assertTrue(client.znc_status_line("There are no channels defined."))
        self.assertEqual(client.detached_channels, [])

    def test_lines_are_shown_when_no_poll_is_waiting_or_it_ran_out(self):
        client = client_for_znc()
        self.assertFalse(client.znc_status_line("| Network | On IRC |"))
        client._znc_poll = {"expires": time.monotonic() - 1, "table": {"borders": 0, "rows": []},
                            "networks": False, "channels": False, "summary": False}
        self.assertFalse(client.znc_status_line("+---+"))
        self.assertIsNone(client._znc_poll)

    def test_other_status_lines_are_not_taken(self):
        client, _ = self.poll()
        self.assertFalse(client.znc_status_line("Connected!"))

    def test_a_status_privmsg_poll_line_is_not_displayed(self):
        import irctokens
        client, _ = self.poll()
        client.statusmsg, client.current_channel, client.channel_messages = "", None, {}
        client.note_playback_time = lambda tokens: None
        client.is_own_line = lambda tokens: False
        client.is_ignored = lambda tokens: False
        shown = []
        client.handle_channel_message = client.prepare_direct_message = lambda *a, **k: shown.append(a)
        client.note_hostmask = lambda *a: None
        asyncio.run(client.prtcl_PRIVMSG(irctokens.tokenise(":*status!znc@znc.in PRIVMSG bob :+---+---+")))
        self.assertEqual(shown, [])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Connect(unittest.TestCase):
    def setUp(self):
        temporary_settings(self)
        base = ("[IRC]\nserver_name = {0}\nserver = znc.example\nport = 6697\nnickname = bob\nznc_connection = True\n"
                "znc_user = bob\nznc_password = pw\nznc_network = {1}\n")
        for name in ("Home", "Second", "Third"):
            save(name, base.format(name, name.lower()))
        save("Elsewhere", base.format("Elsewhere", "x").replace("znc.example", "other.example"))

    def client(self):
        client = client_for_znc()
        client.config, client.loop = "Home", None
        client.reconnecting = False
        clients = {"Home": client}
        connected = []
        client.gui = SimpleNamespace(
            clients=clients,
            find_client=lambda name, config: next(((key, c) for key, c in clients.items() if key.lower() == name), (None, None)),
            apply_server_settings=lambda: None)

        async def init(name, fallback):
            clients[name] = SimpleNamespace(is_connected=False, reconnecting=False, connecting=False, config=name)
        client.gui.init_client_with_config = init

        async def create(other, config):
            connected.append(config)
        client.gui.create_tasks = create
        client.connected = connected
        return client

    def test_every_server_on_the_account_is_loaded_and_connected_but_not_other_accounts(self):
        client = self.client()
        client.is_connected = True
        asyncio.run(client.znc_connect_all())
        self.assertEqual(sorted(client.connected), ["Second", "Third"])
        self.assertIn("Second", client.shown[-1])
        self.assertNotIn("Elsewhere", "".join(client.shown))

    def test_a_server_that_is_already_connected_is_left_alone(self):
        client = self.client()
        client.gui.clients["Second"] = SimpleNamespace(is_connected=True, reconnecting=False, connecting=False, config="Second")
        asyncio.run(client.znc_connect_all())
        self.assertEqual(client.connected, ["Third"])

    def test_nothing_to_connect_says_so(self):
        client = self.client()
        for name in ("Second", "Third"):
            client.gui.clients[name] = SimpleNamespace(is_connected=True, reconnecting=False, connecting=False, config=name)
        asyncio.run(client.znc_connect_all())
        self.assertEqual(client.connected, [])
        self.assertIn("is connected", client.shown[-1])

    def test_import_connect_connects_after_importing(self):
        client = self.client()
        calls = []
        client.znc_add_networks = lambda names, connect=False: calls.append((names, connect))

        async def run():
            await client.cmd_znc(["znc", "import", "connect"])
            for line in TABLE.splitlines():
                status(client, line)
        asyncio.run(run())
        self.assertEqual(calls, [(["libera", "GirlKissingTIps"], True)])

    def test_plain_import_suggests_connectall(self):
        client = self.client()
        client.znc_network = "libera"
        client.gui.apply_server_settings = lambda: None
        client.znc_add_networks(["libera", "GirlKissingTIps"])
        self.assertIn("/znc connectall", "".join(client.shown))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class SwitchOn(unittest.TestCase):
    def setUp(self):
        temporary_settings(self)
        save("Plain", "[IRC]\nserver_name = Plain\nserver = znc.example\nport = 6697\nnickname = bob\n"
                      "znc_connection = False\nsasl_enabled = True\nuse_nickserv_auth = True\n")

    def client(self):
        client = client_for_znc()
        client.znc_connection, client.config, client.server_name = False, "Plain", "Plain"
        return client

    def test_znc_on_ticks_the_box_and_says_what_is_left(self):
        client = self.client()
        asyncio.run(client.cmd_znc(["znc", "on"]))
        saved = config_store.read_server_settings("Plain")
        self.assertEqual([saved.get("IRC", o) for o in ("znc_connection", "sasl_enabled", "use_nickserv_auth")],
                         ["True", "False", "False"])
        text = "".join(client.shown)
        self.assertIn("ZNC Username and ZNC Password", text)
        self.assertIn("/reconnect Plain", text)

    def test_it_is_not_asked_to_fill_in_what_is_there(self):
        save("Plain", "[IRC]\nserver_name = Plain\nznc_user = bob\nznc_password = pw\n")
        client = self.client()
        asyncio.run(client.cmd_znc(["znc", "on"]))
        self.assertNotIn("Fill in", "".join(client.shown))

    def test_other_znc_commands_still_need_a_znc_server(self):
        client = self.client()
        asyncio.run(client.cmd_znc(["znc", "ListNetworks"]))
        self.assertIn("/znc on", client.shown[-1])
        self.assertEqual(client.sent_lines, [])

    def test_znc_on_when_it_is_on_says_so(self):
        client = client_for_znc()
        asyncio.run(client.cmd_znc(["znc", "on"]))
        self.assertIn("already on", client.shown[-1])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Detect(unittest.TestCase):
    def client(self, znc=False):
        client = client_for_znc()
        client.znc_connection = znc
        client.server_caps = {}
        client.znc_noticed = False
        return client

    def test_a_znc_only_capability_is_noticed_once(self):
        client = self.client()
        client.cap_read_list("multi-prefix znc.in/self-message server-time")
        client.cap_read_list("znc.in/playback")
        notes = [text for text in client.shown if "looks like a ZNC" in text]
        self.assertEqual(len(notes), 1)
        self.assertIn("/znc on", notes[0])

    def test_an_ordinary_server_is_not(self):
        client = self.client()
        client.cap_read_list("multi-prefix server-time sasl=PLAIN")
        self.assertEqual(client.shown, [])

    def test_a_server_already_set_up_for_znc_is_not_told(self):
        client = self.client(znc=True)
        client.cap_read_list("znc.in/self-message")
        self.assertEqual(client.shown, [])

    def test_a_new_connection_may_notice_again(self):
        client = self.client()
        client.cap_read_list("znc.in/self-message")
        client.cap_reset()
        client.cap_read_list("znc.in/self-message")
        self.assertEqual(len([t for t in client.shown if "looks like a ZNC" in t]), 2)


if __name__ == "__main__":
    unittest.main()
