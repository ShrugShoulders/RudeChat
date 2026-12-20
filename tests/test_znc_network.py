"""One ZNC account, several networks: ``znc_network`` picks the network in the login."""
import asyncio
import unittest

from test_capabilities import make_client, RudeChatClient


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ZncNetwork(unittest.TestCase):
    def login(self, password="secret", user="amy", network=""):
        client = make_client()
        client.znc_password, client.znc_user, client.znc_network = password, user, network
        return client.znc_login()

    def test_without_a_network_the_password_is_sent_as_written(self):
        self.assertEqual(self.login(), "secret")
        self.assertEqual(self.login("amy/libera:secret"), "amy/libera:secret")

    def test_a_network_is_put_into_the_login(self):
        self.assertEqual(self.login(network="libera"), "amy/libera:secret")

    def test_two_entries_on_one_account_log_in_differently(self):
        self.assertNotEqual(self.login(network="libera"), self.login(network="rizon"))

    def test_a_password_that_already_names_the_user_is_not_prefixed_twice(self):
        for password in ("amy:secret", "amy/old:secret"):
            self.assertEqual(self.login(password, network="libera"), "amy/libera:secret")

    def test_a_colon_in_the_password_is_kept(self):
        self.assertEqual(self.login("se:cret", network="libera"), "amy/libera:se:cret")

    def test_a_network_in_the_username_is_replaced(self):
        self.assertEqual(self.login(user="amy/old", network="libera"), "amy/libera:secret")

    def test_no_password_sends_nothing(self):
        self.assertFalse(self.login(password="", network="libera"))

    def test_the_setting_is_read_and_editable(self):
        from rudechat4.GUI.rude_config_server import RudeConfigServer
        self.assertIn("znc_network", [row[0] for row in RudeChatClient._CONNECT_SETTINGS])
        self.assertIn("znc_network", RudeConfigServer.BLANK_BY_DEFAULT)


if __name__ == "__main__":
    unittest.main()
