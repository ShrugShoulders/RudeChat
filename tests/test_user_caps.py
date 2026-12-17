"""The request_capabilities and disabled_capabilities server settings."""
import asyncio
import types
import unittest

try:
    import irctokens
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class UserCapabilities(unittest.TestCase):
    def negotiate(self, offered, request="", disabled="", sasl=False):
        client = make_client()
        client.sasl_enabled = sasl
        client.request_capabilities, client.disabled_capabilities = request, disabled
        sent = []

        async def send(text):
            sent.append(text)
        client.send_message = send
        asyncio.run(client.prtcl_CAP(irctokens.tokenise(f":irc.example CAP * LS :{offered}")))
        return client, [line.removeprefix("CAP REQ :") for line in sent]

    def test_a_named_capability_is_requested_only_when_offered(self):
        sent = self.negotiate("batch draft/thing", request="Draft/Thing, draft/missing batch")[1]
        self.assertEqual(sent.count("draft/thing"), 1)
        self.assertEqual(sent.count("batch"), 1)
        self.assertNotIn("draft/missing", sent)

    def test_a_disabled_capability_is_never_requested(self):
        sent = self.negotiate("batch echo-message", request="batch", disabled="BATCH away-notify")[1]
        self.assertNotIn("batch", sent)
        self.assertNotIn("away-notify", sent)
        self.assertIn("echo-message", sent)
        self.assertNotIn("CAP END", sent)  # The other main ones are still to be answered

    def test_negotiation_still_ends_with_every_main_one_disabled(self):
        sent = self.negotiate("batch", disabled="away-notify,account-notify,extended-join")[1]
        self.assertEqual(sent, ["batch", "CAP END"])

    def test_disabling_sasl_here_does_nothing(self):
        self.assertIn("sasl", self.negotiate("sasl", disabled="sasl", sasl=True)[1])

    def test_an_ack_of_only_a_named_capability_does_not_end_the_negotiation(self):
        client = self.negotiate("draft/thing", request="draft/thing", sasl=False)[0]
        ended = []

        async def end():
            ended.append(True)
        client.cap_end = end
        asyncio.run(client.prtcl_CAP(irctokens.tokenise(":irc.example CAP me ACK :draft/thing")))
        self.assertIn("draft/thing", client.enabled_caps)
        self.assertEqual(ended, [])


if __name__ == "__main__":
    unittest.main()
