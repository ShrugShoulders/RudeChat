"""Without TLS, the server password waits until the server has had the chance to ask for TLS (sts)."""
import asyncio
import unittest

from test_capabilities import make_client, RudeChatClient
from rudechat4.Client.client_ircv3 import StsUpgrade


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class HeldPassword(unittest.TestCase):
    def client(self, **settings):
        client = make_client(ssl_enabled=False, server="irc.example.net", nickname="Me", sasl_enabled=False,
                             znc_connection=False, **settings)
        client.show_text = lambda text, store=True: None
        client.registering = True
        client.held_pass = "PASS s3cret"
        asyncio.run(client.send_initial_commands())
        return client

    def passwords(self, client):
        return [line for line in client.sent if line.startswith("PASS")]

    def test_only_cap_ls_goes_out_first(self):
        self.assertEqual(self.client().sent, ["CAP LS 302"])

    def test_the_rest_follows_in_order_once_released(self):
        client = self.client()
        asyncio.run(client.release_registration())
        asyncio.run(client.release_registration())   # Twice sends it once
        self.assertEqual(client.sent, ["CAP LS 302", "PASS s3cret", "NICK Me", "USER Me 0 * :Me"])

    def test_a_server_that_asks_for_tls_never_gets_the_password(self):
        client = self.client()
        client.server_caps["sts"] = "port=6697"
        with self.assertRaises(StsUpgrade):
            asyncio.run(client.sts_check())
        self.assertEqual(self.passwords(client), [])


if __name__ == "__main__":
    unittest.main()
