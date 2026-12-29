"""WHOIS extras, WHOWAS and the replies to commands typed with /quote. No network and no GUI window."""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client, RudeChatClient


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ExtraReplies(unittest.TestCase):
    def client(self):
        client = make_client(nickname="Me", whois_data={}, whois_requested=set(), solicited={}, away_users_dict={})
        client.shown, client.server_lines = [], []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.add_server_message = lambda text, in_view=False, into=client.server_lines: into.append(text)
        return client

    def whois(self, client, *lines):
        for line in lines:
            asyncio.run(client.bprtcl_whois_replies(irctokens.tokenise(f":s {line}")))

    def test_registered_host_and_modes_join_the_whois_record(self):
        client = self.client()
        self.whois(client, "311 Me bob u h * :Bob", "307 Me bob :has identified for this nick",
                   "378 Me bob :is connecting from *@h 1.2.3.4", "379 Me bob :is using modes +i")
        record = client.whois_data["bob"]
        self.assertEqual((record["Registered"], record["Connecting From"], record["Modes"]),
                         ("has identified for this nick", "is connecting from *@h 1.2.3.4", "is using modes +i"))

    def test_outside_a_whois_they_are_ordinary_server_lines(self):
        client = self.client()
        self.whois(client, "307 Me bob :has identified for this nick")
        self.assertEqual((client.whois_data, len(client.server_lines)), ({}, 1))

    def test_whowas_is_shown_with_its_server_line(self):
        client = self.client()
        client.prtcl_whowas(irctokens.tokenise(":s 314 Me bob u h * :Bob"))
        self.whois(client, "312 Me bob irc.example.net :Sat Dec 26")
        client.prtcl_whowas(irctokens.tokenise(":s 369 Me bob :End of WHOWAS"))
        self.assertEqual(client.shown, ["WHOWAS bob: u@h (Bob)\n", "  Server: irc.example.net Sat Dec 26\n",
                                        "End of WHOWAS for bob\n"])
        self.assertEqual(client.whowas_nicks, set())

    def test_replies_to_quoted_commands_are_shown_in_the_chat(self):
        client = self.client()
        for line in ("221 Me +iw", "303 Me :", "364 Me * hub.example :0 The hub", "705 Me index :Help text"):
            client.prtcl_info_reply(irctokens.tokenise(f":s {line}"))
        self.assertEqual([text.split(": ", 1)[1] for text in client.shown],
                         ["Your user modes: +iw\n", "Online: none of them\n", "* hub.example: 0 The hub\n",
                          "index: Help text\n"])


if __name__ == "__main__":
    unittest.main()
