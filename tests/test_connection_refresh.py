"""Connection options (address, port, SSL, ignore_cert, proxy, login) are read again at every connect, so a change
in the config window applies without restarting. No network and no GUI window."""
import asyncio
import os
import re
import ssl
import tempfile
import types
import unittest
from pathlib import Path

from test_capabilities import make_client, RudeChatClient

TEMPLATE = Path(__file__).resolve().parent.parent / "src" / "rudechat4" / "DefaultConfig" / "libera.rudeserver"

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Util import config_store
from settings_helper import save, temporary_settings


def write_server_file(folder, **changes):
    """A copy of the template with some options changed."""
    text = TEMPLATE.read_text(encoding="utf-8")
    for key, value in changes.items():
        text, count = re.subn(rf"^{key}\s*=.*$", f"{key} = {value}", text, flags=re.M)
        assert count == 1, key
    return save("libera", text)


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Refresh(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        temporary_settings(self, self.dir.name)

    def client(self, **settings):
        values = dict(ssl_enabled=True, ignore_cert=False, server="old.example.net", port=6697, server_password=None,
                      znc_password=None, nickname="Old", use_nickserv_auth=False, nickserv_password=None,
                      use_auto_join=True, auto_rejoin=True, sasl_enabled=False, sasl_username=None, sasl_password=None,
                      sasl_mechanism="auto", sasl_cert="", sasl_key="", sasl_ecdsa_key="", znc_connection=False,
                      znc_user=None, proxy_type="none", proxy_host="", proxy_port=9050, proxy_username="",
                      proxy_password="", server_name="Libera", is_connected=False, channel_messages={})
        values.update(settings)
        client = make_client(**values)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.sasl_cert_loaded = False
        client.writer = None

        async def close_connection():
            pass

        client.close_connection = close_connection
        return client

    def connect(self, client, path):
        """Connect with a fake socket. Returns the ssl argument the connection was opened with."""
        seen = []

        async def fake_open(*args, **kwargs):
            seen.append(kwargs.get("ssl"))
            return object(), object()

        original = asyncio.open_connection
        asyncio.open_connection = fake_open
        try:
            asyncio.run(client.connect_to_server(path))
        finally:
            asyncio.open_connection = original
        return seen[0]

    def test_turning_ssl_off_applies_at_the_next_connect(self):
        path = write_server_file(self.dir.name, ssl_enabled="False", port="6667", server="irc.example.net")
        client = self.client()
        self.assertIsNone(self.connect(client, path))     # No SSL context at all
        self.assertEqual((client.ssl_enabled, client.port, client.server), (False, 6667, "irc.example.net"))

    def test_ignore_cert_applies_at_the_next_connect(self):
        path = write_server_file(self.dir.name, ssl_enabled="True", ignore_cert="True")
        client = self.client(ignore_cert=False)
        context = self.connect(client, path)
        self.assertEqual(context.verify_mode, ssl.CERT_NONE)
        self.assertFalse(context.check_hostname)

    def test_certificates_are_checked_when_ignore_cert_is_off(self):
        path = write_server_file(self.dir.name, ssl_enabled="True", ignore_cert="False")
        client = self.client(ignore_cert=True)
        context = self.connect(client, path)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_the_changed_names_are_shown_but_never_a_value(self):
        path = write_server_file(self.dir.name, ssl_enabled="False", sasl_password="hunter2secret")
        client = self.client(sasl_password="old-secret")
        self.connect(client, path)
        text = "".join(client.shown)
        self.assertIn("Using the new connection settings", text)
        self.assertIn("ssl_enabled", text)
        self.assertIn("sasl_password", text)
        self.assertNotIn("hunter2secret", text)
        self.assertNotIn("old-secret", text)

    def test_nothing_is_said_when_nothing_changed(self):
        path = write_server_file(self.dir.name)
        client = self.client(**{k: v for k, v in client_values_from(path).items()})
        self.connect(client, path)
        self.assertNotIn("Using the new connection settings", "".join(client.shown))

    def test_the_server_name_is_never_changed_by_a_refresh(self):
        path = write_server_file(self.dir.name, server_name="Renamed")
        client = self.client(server_name="Libera")
        self.connect(client, path)
        self.assertEqual(client.server_name, "Libera")

    def test_a_file_that_cannot_be_read_keeps_the_settings_and_says_so(self):
        client = self.client(ssl_enabled=False, server="keep.example.net", port=6667)
        self.assertIsNone(self.connect(client, "missing"))
        self.assertEqual((client.ssl_enabled, client.server, client.port), (False, "keep.example.net", 6667))
        self.assertIn("Connecting with the settings already loaded", "".join(client.shown))

    def test_a_bad_option_keeps_the_settings_and_says_so(self):
        path = write_server_file(self.dir.name, port="notaport")
        client = self.client(ssl_enabled=False, port=6667)
        self.connect(client, path)
        self.assertEqual(client.port, 6667)
        self.assertIn("port", "".join(client.shown))

    def test_a_bad_proxy_setting_is_refused_before_anything_is_applied(self):
        path = write_server_file(self.dir.name, proxy_type="socks5", proxy_host="", ssl_enabled="True")
        client = self.client(ssl_enabled=False, proxy_type="none")
        self.connect(client, path)
        self.assertEqual((client.ssl_enabled, client.proxy_type), (False, "none"))

    def test_the_file_is_read_again_on_every_connect(self):
        path = write_server_file(self.dir.name, ssl_enabled="False")
        client = self.client()
        self.assertIsNone(self.connect(client, path))
        write_server_file(self.dir.name, ssl_enabled="True", ignore_cert="True")
        self.assertEqual(self.connect(client, path).verify_mode, ssl.CERT_NONE)


def client_values_from(path):
    """The connection options of a file as the client would hold them, to build a client that already matches."""
    holder = types.SimpleNamespace()
    config = RudeChatClient._load_config(path)
    values = RudeChatClient._read_settings(config, RudeChatClient._CONNECT_SETTINGS)
    values["proxy_type"] = values["proxy_type"].strip().lower()
    values["nickserv_password"] = config.get("IRC", "nickserv_password") if values["use_nickserv_auth"] else None
    return values


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ReloadNotice(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        temporary_settings(self, self.dir.name)

    def client(self, path, connected, **settings):
        values = client_values_from(path)
        values.update(settings)
        client = make_client(**values, server_name="Libera", is_connected=connected)
        client.shown, client.notes = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.add_server_message = lambda text, in_view=False: client.notes.append(text)
        client.gui = types.SimpleNamespace(update_nick_channel_label=lambda: None)
        client.gui.irc_client = client
        client.join_new_channels = lambda: None
        client.watcher = types.SimpleNamespace(reload_config=lambda: None)
        client.config = path
        return client

    def test_a_live_connection_is_told_how_to_apply_a_change_and_keeps_its_settings(self):
        path = write_server_file(self.dir.name, ssl_enabled="False", port="6667")
        client = self.client(path, True, ssl_enabled=True, port=6697)
        client.reload_config(path)
        self.assertTrue(client.ssl_enabled)
        self.assertEqual(client.port, 6697)
        note = "".join(client.notes)
        self.assertIn("ssl_enabled", note)
        self.assertIn("/reconnect Libera", note)
        self.assertEqual(client.shown, client.notes)

    def test_no_notice_when_the_connection_options_did_not_change(self):
        path = write_server_file(self.dir.name)
        client = self.client(path, True)
        client.reload_config(path)
        self.assertEqual((client.notes, client.shown), ([], []))

    def test_no_notice_when_not_connected(self):
        path = write_server_file(self.dir.name, ssl_enabled="False")
        client = self.client(path, False, ssl_enabled=True)
        client.reload_config(path)
        self.assertEqual(client.notes, [])

    def test_the_other_options_still_apply_at_once(self):
        path = write_server_file(self.dir.name, use_time_stamp="False")
        client = self.client(path, True, use_time_stamp=True)
        client.reload_config(path)
        self.assertFalse(client.use_time_stamp)

    def test_a_bad_connection_option_is_reported_and_the_rest_still_applies(self):
        good = write_server_file(self.dir.name)
        client = self.client(good, True, use_time_stamp=True)
        bad = write_server_file(self.dir.name, use_time_stamp="False", port="notaport")
        client.reload_config(bad)
        self.assertFalse(client.use_time_stamp)
        self.assertIn("have a problem", "".join(client.shown))
        self.assertEqual(client.notes, [])


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ReconnectCommand(unittest.TestCase):
    def setup(self, connected=True):
        client = make_client(server_name="Libera", is_connected=connected, reconnecting=False)
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        calls = []

        async def disconnect(name=None):
            calls.append(("disconnect", name))

        async def client_connect(name):
            calls.append(("connect", name))

        client.disconnect = disconnect
        client.gui = types.SimpleNamespace(clients={"Libera": client}, client_connect=client_connect)
        return client, calls

    def test_a_connected_server_is_disconnected_then_connected(self):
        client, calls = self.setup(True)
        asyncio.run(client.cmd_reconnect(["/reconnect"]))
        self.assertEqual(calls, [("disconnect", "Libera"), ("connect", "Libera")])

    def test_a_server_that_is_down_is_just_connected(self):
        client, calls = self.setup(False)
        asyncio.run(client.cmd_reconnect(["/reconnect", "libera"]))
        self.assertEqual(calls, [("connect", "Libera")])

    def test_an_unknown_server_is_reported(self):
        client, calls = self.setup()
        asyncio.run(client.cmd_reconnect(["/reconnect", "nowhere"]))
        self.assertEqual(calls, [])
        self.assertIn("No client found", client.shown[0])

    def test_the_command_is_known_to_help_and_tab_completion(self):
        from rudechat4.Components.rude_input_filters import COMMAND_LIST
        self.assertIn("reconnect", COMMAND_LIST)


if __name__ == "__main__":
    unittest.main()
