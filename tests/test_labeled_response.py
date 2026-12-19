"""labeled-response: labels on what the user types, and replies tied back to the command."""
import asyncio
import unittest

import irctokens

from test_capabilities import make_client, RudeChatClient


class FakeWriter:
    def __init__(self):
        self.data = b""

    def write(self, data):
        self.data += data

    async def drain(self):
        pass

    def is_closing(self):
        return False


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class LabeledResponse(unittest.TestCase):
    def client(self, on=True):
        client = make_client()
        client.__dict__.pop('send_message', None)   # make_client records lines; these tests want the real writer
        client.writer = FakeWriter()
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.server = "example.net"
        if on:
            client.enabled_caps.add("labeled-response")
        client.send_limiter.configure(100, 0)
        return client

    def lines(self, client):
        return client.writer.data.decode().split("\r\n")[:-1]

    def test_the_capability_is_asked_for(self):
        self.assertIn("labeled-response", RudeChatClient.CAP_EXTRAS)

    def test_a_typed_line_gets_a_label_when_the_cap_is_on(self):
        client = self.client()
        asyncio.run(client.send_user_message("JOIN #chat"))
        sent = self.lines(client)[0]
        self.assertTrue(sent.startswith("@label=rc"), sent)
        self.assertTrue(sent.endswith(" JOIN #chat"))

    def test_nothing_is_added_when_the_cap_is_off(self):
        client = self.client(on=False)
        asyncio.run(client.send_user_message("JOIN #chat"))
        self.assertEqual(self.lines(client), ["JOIN #chat"])

    def test_protocol_lines_are_not_labeled(self):
        client = self.client()
        asyncio.run(client.send_message("PONG x"))
        self.assertEqual(self.lines(client), ["PONG x"])

    def test_the_label_keeps_the_command_and_target_but_never_a_password(self):
        client = self.client()
        for line, expected in (("JOIN #chat", "JOIN #chat"), ("PRIVMSG bob :hello there", "PRIVMSG bob"),
                               ("PRIVMSG NickServ :IDENTIFY hunter2", "PRIVMSG NickServ"), ("OPER me hunter2", "OPER"),
                               ("PASS hunter2", "PASS"), ("AWAY", "AWAY")):
            label = client.label_for_send(line)["label"]
            self.assertEqual(client.label_table.get(label)["command"], expected, line)
            self.assertNotIn("hunter2", repr(client.label_table.pending))

    def reply(self, client, line):
        tokens = irctokens.tokenise(line)
        client.note_label(tokens)
        context = client.reply_context()
        client.finish_label(tokens)
        return context

    def test_a_single_labeled_reply_names_its_command_and_ends_the_label(self):
        client = self.client()
        label = client.label_for_send("JOIN #secret")["label"]
        self.assertEqual(self.reply(client, f"@label={label} :s 475 rude #secret :Cannot join"), " (in reply to JOIN #secret)")
        self.assertIsNone(client.label_table.get(label))

    def test_a_labeled_batch_covers_every_line_inside_until_it_closes(self):
        client = self.client()
        label = client.label_for_send("WHOIS bob")["label"]
        batch_open = irctokens.tokenise(f"@label={label} :s BATCH +b1 labeled-response")
        client.note_label(batch_open)
        client.prtcl_BATCH(batch_open)
        client.finish_label(batch_open)
        self.assertIsNotNone(client.label_table.get(label))
        self.assertEqual(self.reply(client, "@batch=b1 :s 311 rude bob u h * :Bob"), " (in reply to WHOIS bob)")
        self.assertEqual(self.reply(client, "@batch=b1 :s 318 rude bob :End"), " (in reply to WHOIS bob)")
        self.assertIsNotNone(client.label_table.get(label))
        client.prtcl_BATCH(irctokens.tokenise(":s BATCH -b1"))
        self.assertIsNone(client.label_table.get(label))

    def test_a_nested_batch_inherits_the_label(self):
        client = self.client()
        label = client.label_for_send("LIST")["label"]
        client.prtcl_BATCH(irctokens.tokenise(f"@label={label} :s BATCH +o labeled-response"))
        client.prtcl_BATCH(irctokens.tokenise("@batch=o :s BATCH +i netjoin a b"))
        self.assertEqual(self.reply(client, "@batch=i :s 322 rude #a 3 :t"), " (in reply to LIST)")

    def test_an_ack_ends_the_label_and_shows_nothing(self):
        client = self.client()
        label = client.label_for_send("AWAY")["label"]
        client.prtcl_ACK(irctokens.tokenise(f"@label={label} :s ACK"))
        self.assertIsNone(client.label_table.get(label))
        self.assertEqual(client.shown, [])

    def test_an_unlabeled_line_has_no_context(self):
        client = self.client()
        client.label_for_send("JOIN #a")
        self.assertEqual(self.reply(client, ":s 475 rude #a :Cannot join"), "")

    def test_an_unknown_label_has_no_context(self):
        client = self.client()
        self.assertEqual(self.reply(client, "@label=rcffff :s 475 rude #a :Cannot join"), "")

    def test_a_failed_command_says_which_it_was(self):
        client = self.client()
        label = client.label_for_send("JOIN #secret")["label"]
        tokens = irctokens.tokenise(f"@label={label} :s FAIL JOIN BAD_KEY #secret :Bad key")
        client.note_label(tokens)
        client.prtcl_standard_reply(tokens)
        self.assertIn("(in reply to JOIN #secret)", client.shown[0])

    def test_an_unhandled_error_numeric_says_which_command_it_was(self):
        client = self.client()
        label = client.label_for_send("MODE #a +b x")["label"]
        line = f"@label={label} :s 482 rude #a :You're not channel operator"
        tokens = irctokens.tokenise(line)
        client.note_label(tokens)
        client.prtcl_unhandled(tokens, line)
        self.assertIn("(in reply to MODE #a)", client.shown[0])

    def test_labels_start_over_with_a_new_connection(self):
        client = self.client()
        label = client.label_for_send("JOIN #a")["label"]
        client.cap_reset()
        self.assertIsNone(client.label_table.get(label))


if __name__ == "__main__":
    unittest.main()
