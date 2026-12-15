"""Check that CAP END is sent once per connection by every SASL path, and the WHO "mode" text in User Data.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import unittest

import irctokens

import test_sasl_client as sasl
import test_account_cache as accounts
from test_capabilities import RudeChatClient


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class CapEndOnce(unittest.TestCase):
    def client(self):
        client = sasl.make_client()
        client.znc_connection = False
        client.use_nickserv_auth = False
        client.use_auto_join = False
        return client

    def welcome(self, client, *lines):
        chunks = [line.encode() + b"\r\n" for line in lines] + [b""]

        class Reader:
            async def read(self, size):
                return chunks.pop(0)

        client.reader = Reader()
        with self.assertRaises(ConnectionError):
            asyncio.run(client._await_welcome_message())

    def test_a_give_up_sends_cap_end_once(self):
        client = self.client()
        asyncio.run(client.sasl_give_up())
        asyncio.run(client.cap_end())
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_a_give_up_after_cap_end_sends_nothing(self):
        client = self.client()
        asyncio.run(client.cap_end())
        asyncio.run(client.sasl_give_up())
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_a_903_sends_cap_end_once(self):
        client = self.client()
        asyncio.run(client.prtcl_903())
        asyncio.run(client.cap_end())
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_a_later_ack_after_a_903_sends_no_second_cap_end(self):
        client = self.client()
        asyncio.run(client.prtcl_903())
        sasl.feed(client, ":s CAP bob ACK :away-notify")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_a_later_nak_after_a_give_up_sends_no_second_cap_end(self):
        client = self.client()
        asyncio.run(client.sasl_give_up())
        sasl.feed(client, ":s CAP bob NAK :away-notify")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_907_during_registration_sends_cap_end_once(self):
        client = self.client()
        self.welcome(client, ":srv 907 bob :You have already authenticated")
        self.assertEqual(client.sent.count("CAP END"), 1)
        sasl.feed(client, ":s CAP bob NAK :away-notify")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_907_after_cap_end_sends_no_second_one(self):
        client = self.client()
        asyncio.run(client.cap_end())
        self.welcome(client, ":srv 907 bob :You have already authenticated")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_a_failed_sasl_after_cap_end_sends_no_second_one(self):
        client = self.client()
        asyncio.run(client.cap_end())
        self.welcome(client, ":srv 904 bob :SASL authentication failed")
        self.assertEqual(client.sent.count("CAP END"), 1)

    def test_a_failed_sasl_sends_cap_end_when_none_was_sent(self):
        client = self.client()
        self.welcome(client, ":srv 902 bob :You must use a nick assigned to you")
        self.assertEqual(client.sent.count("CAP END"), 1)


class WhoModes(unittest.TestCase):
    def modes(self, *replies):
        client = accounts.make_client()
        for channel, status in replies:
            asyncio.run(client.bprtcl_who_replies(
                irctokens.tokenise(f":s 354 rude {channel} user host srv bob {status} 0 0 :Real Name")))
        return client.who_user_data["bob"]["mode"]

    def test_a_user_with_no_modes_has_no_empty_brackets(self):
        self.assertEqual(self.modes(("#a", "H")), "No Modes")

    def test_a_user_with_a_mode_shows_it(self):
        self.assertEqual(self.modes(("#a", "H@")), "#a(@)")

    def test_a_changed_status_replaces_the_old_one(self):
        self.assertEqual(self.modes(("#a", "H"), ("#a", "H@"), ("#a", "H+")), "#a(+)")

    def test_a_status_that_is_lost_is_removed(self):
        self.assertEqual(self.modes(("#a", "H@"), ("#a", "H")), "No Modes")

    def test_each_channel_appears_once(self):
        self.assertEqual(self.modes(("#a", "H@"), ("#b", "H+"), ("#a", "H@"), ("#b", "H")), "#a(@)")

    def test_two_channels_are_listed_in_order(self):
        self.assertEqual(self.modes(("#a", "H@"), ("#b", "H+")), "#a(@), #b(+)")

    def test_the_reported_run(self):
        self.assertEqual(self.modes(("#a", "H"), ("#b", "H@"), ("#a", "H+")), "#b(@), #a(+)")

    def test_merge_ignores_text_that_is_not_an_entry(self):
        merge = RudeChatClient.merge_who_modes
        self.assertEqual(merge("No Modes", "#a", "@"), "#a(@)")
        self.assertEqual(merge("junk, #a(@)", "#b", "+"), "#a(@), #b(+)")
        self.assertEqual(merge("", "#a", ""), "No Modes")


if __name__ == "__main__":
    unittest.main()
