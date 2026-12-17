"""A channel list too long for one WHOIS line is kept whole."""
import asyncio
import types
import unittest

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class WhoisChannels(unittest.TestCase):
    def test_several_319_lines_add_up_and_a_new_whois_starts_over(self):
        client = make_client()
        client.whois_data = {}

        def reply(command, *params):
            asyncio.run(client.bprtcl_whois_replies(
                types.SimpleNamespace(command=command, params=["me", "bob", *params])))

        for _ in range(2):
            reply("311", "user", "host", "*", "Bob")
            reply("319", "@#a +#b ")
            reply("319", "#c")
            self.assertEqual(client.whois_data["bob"]["Channels"], "@#a +#b #c")


if __name__ == "__main__":
    unittest.main()
