"""Strict transport security: upgrading a plaintext connection, saving the policy, and using it later."""
import asyncio
import os
import tempfile
import unittest

from test_capabilities import make_client, RudeChatClient
from rudechat4.Client.client_ircv3 import StsUpgrade


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Sts(unittest.TestCase):
    def client(self, ssl=False, port=6667, ignore_cert=False, **settings):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        client = make_client(**settings)
        client.sts_path = os.path.join(folder.name, "sts.json")
        client.server = "Irc.Example.net"
        client.ssl_enabled, client.port, client.ignore_cert = ssl, port, ignore_cert
        client.registering = True
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.add_server_message = lambda text, in_view=False: client.shown.append(text)
        client.disabled_capabilities = settings.get("disabled_capabilities", "")
        return client

    def advertise(self, client, value):
        client.server_caps["sts"] = value
        return asyncio.run(client.sts_check())

    def test_a_plaintext_connection_with_a_port_is_redone_over_tls(self):
        client = self.client()
        with self.assertRaises(StsUpgrade):
            self.advertise(client, "port=6697,duration=100")
        self.assertEqual(client.sts_upgrade_port, 6697)

    def test_the_duration_is_ignored_on_a_plaintext_connection(self):
        client = self.client()
        with self.assertRaises(StsUpgrade):
            self.advertise(client, "port=6697,duration=100")
        self.assertIsNone(client.sts_store().policy(client.server))

    def test_a_plaintext_connection_with_no_port_is_left_alone(self):
        client = self.client()
        self.advertise(client, "duration=100")
        self.assertIsNone(client.sts_upgrade_port)

    def test_the_upgrade_is_only_acted_on_while_registering(self):
        client = self.client()
        client.registering = False   # A CAP NEW later in the session
        self.advertise(client, "port=6697")
        self.assertIsNone(client.sts_upgrade_port)

    def test_a_secure_connection_saves_the_policy(self):
        client = self.client(ssl=True, port=6697)
        self.advertise(client, "port=9999,duration=86400,preload")
        policy = client.sts_store().policy(client.server)
        self.assertEqual(policy["port"], 6697)   # The port connected to. A port tag on a secure connection means nothing.
        self.assertIn("saved", client.shown[0])

    def test_a_refresh_says_nothing(self):
        client = self.client(ssl=True, port=6697)
        self.advertise(client, "duration=86400")
        client.shown.clear()
        self.advertise(client, "duration=172800")
        self.assertEqual(client.shown, [])

    def test_nothing_is_saved_when_the_certificate_is_not_checked(self):
        client = self.client(ssl=True, port=6697, ignore_cert=True)
        self.advertise(client, "duration=86400")
        self.assertIsNone(client.sts_store().policy(client.server))

    def test_a_duration_of_zero_removes_the_policy(self):
        client = self.client(ssl=True, port=6697)
        self.advertise(client, "duration=86400")
        client.shown.clear()
        self.advertise(client, "duration=0")
        self.assertIsNone(client.sts_store().policy(client.server))
        self.assertIn("removed", client.shown[0])

    def test_a_secure_connection_with_no_duration_changes_nothing(self):
        client = self.client(ssl=True, port=6697)
        self.advertise(client, "duration=86400")
        self.advertise(client, "preload")
        self.assertIsNotNone(client.sts_store().policy(client.server))

    def test_sts_can_be_turned_off_with_disabled_capabilities(self):
        client = self.client(disabled_capabilities="sts")
        self.advertise(client, "port=6697,duration=100")
        self.assertIsNone(client.sts_upgrade_port)
        secure = self.client(ssl=True, port=6697, disabled_capabilities="Sts")
        self.advertise(secure, "duration=100")
        self.assertIsNone(secure.sts_store().policy(secure.server))

    def test_no_sts_capability_does_nothing(self):
        client = self.client()
        asyncio.run(client.sts_check())
        self.assertIsNone(client.sts_upgrade_port)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class UsingAPolicy(unittest.TestCase):
    def client(self, ssl=False, port=6667):
        return Sts.client(self, ssl=ssl, port=port)

    def test_a_saved_policy_moves_a_plaintext_server_to_tls(self):
        client = self.client()
        client.sts_store().remember(client.server, 6697, 1000)
        client.sts_apply()
        self.assertEqual((client.ssl_enabled, client.port), (True, 6697))
        self.assertIn("TLS on port 6697", client.shown[0])

    def test_the_settings_come_back_before_they_are_read_again(self):
        client = self.client()
        client.sts_store().remember(client.server, 6697, 1000)
        client.sts_apply()
        client.sts_undo()
        self.assertEqual((client.ssl_enabled, client.port), (False, 6667))
        client.sts_undo()   # Twice is harmless
        self.assertEqual((client.ssl_enabled, client.port), (False, 6667))

    def test_a_server_that_asked_for_an_upgrade_is_connected_over_tls_next(self):
        client = self.client()
        client.sts_upgrade_port = 6697
        client.sts_apply()
        self.assertEqual((client.ssl_enabled, client.port), (True, 6697))
        self.assertIsNone(client.sts_upgrade_port)

    def test_no_policy_leaves_the_address_alone(self):
        client = self.client()
        client.sts_apply()
        self.assertEqual((client.ssl_enabled, client.port), (False, 6667))

    def test_a_tls_server_keeps_its_own_port(self):
        client = self.client(ssl=True, port=7000)
        client.sts_store().remember(client.server, 6697, 1000)
        client.sts_apply()
        self.assertEqual((client.ssl_enabled, client.port), (True, 7000))

    def test_an_ended_policy_is_not_used(self):
        client = self.client()
        client.sts_store().remember(client.server, 6697, 1000)
        stored = client.sts_store()
        stored.policies[stored.key(client.server)]["expires"] = 1.0
        stored._save()
        client.sts_apply()
        self.assertEqual((client.ssl_enabled, client.port), (False, 6667))

    def test_a_disabled_sts_ignores_the_policy(self):
        client = Sts.client(self, disabled_capabilities="sts")
        client.sts_store().remember(client.server, 6697, 1000)
        client.sts_apply()
        self.assertFalse(client.ssl_enabled)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ConnectAgain(unittest.TestCase):
    def client(self, failures):
        client = Sts.client(self)
        client.calls = []

        async def connect_to_server(config_file):
            client.calls.append("connect")

        async def send_initial_commands():
            client.calls.append("register")

        async def wait_for_welcome(config_file):
            client.calls.append("welcome")
            if failures and client.calls.count("welcome") <= failures:
                raise StsUpgrade("use TLS")

        async def close_connection():
            client.calls.append("close")

        async def request_playback():
            client.calls.append("playback")

        client.connect_to_server, client.send_initial_commands = connect_to_server, send_initial_commands
        client.wait_for_welcome, client.close_connection, client.request_playback = wait_for_welcome, close_connection, request_playback
        return client

    def test_an_upgrade_connects_a_second_time(self):
        client = self.client(failures=1)
        asyncio.run(client.connect("x"))
        self.assertEqual(client.calls, ["connect", "register", "welcome", "close", "connect", "register", "welcome", "playback"])

    def test_a_normal_connect_is_one_pass(self):
        client = self.client(failures=0)
        asyncio.run(client.connect("x"))
        self.assertEqual(client.calls, ["connect", "register", "welcome", "playback"])

    def test_it_does_not_loop_for_ever(self):
        client = self.client(failures=5)
        with self.assertRaises(StsUpgrade):
            asyncio.run(client.connect("x"))
        self.assertEqual(client.calls.count("connect"), 2)


if __name__ == "__main__":
    unittest.main()
