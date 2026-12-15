import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rudechat4.Client import rude_ircutil as u
from test_capabilities import make_client


class Report(unittest.TestCase):
    OFFERED = {"echo-message": "", "batch": "", "sasl": "PLAIN,EXTERNAL", "sts": "port=6697", "away-notify": ""}

    def test_one_capability_in_each_state(self):
        args = (self.OFFERED, {"echo-message"}, {"echo-message", "batch"})
        self.assertEqual(u.capability_report(*args, name="echo-message"), ["echo-message: enabled"])
        self.assertEqual(u.capability_report(*args, name="batch"), ["batch: requested, the server has not answered"])
        self.assertEqual(u.capability_report(*args, name="away-notify"), ["away-notify: offered by the server, not requested"])
        self.assertEqual(u.capability_report(*args, name="chathistory"), ["chathistory: not offered by this server"])

    def test_a_value_is_shown(self):
        report = u.capability_report(self.OFFERED, set(), set(), name="SASL")
        self.assertEqual(report, ["sasl: offered by the server, not requested (value: PLAIN,EXTERNAL)"])

    def test_the_groups(self):
        report = u.capability_report(self.OFFERED, {"echo-message"}, {"echo-message", "batch"})
        self.assertEqual(report, [
            "Capabilities: 1 enabled, 1 waiting for an answer, 3 offered but not requested.",
            "Enabled: echo-message",
            "Requested, no answer yet: batch",
            "Offered, not requested: away-notify, sasl=PLAIN,EXTERNAL, sts=port=6697",
        ])

    def test_nothing_known_yet(self):
        self.assertIn("No capabilities yet", u.capability_report({}, set(), set())[0])


class Command(unittest.TestCase):
    def client(self):
        client = make_client()
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        return client

    def test_caps_lists_what_the_connection_negotiated(self):
        client = self.client()
        client.cap_read_list("echo-message batch message-tags")
        client.enabled_caps.update({"echo-message", "batch"})
        client.cap_requested.update({"echo-message", "batch", "message-tags"})
        client.cmd_caps(["caps"])
        text = "".join(client.shown)
        self.assertIn("Enabled: batch, echo-message", text)
        self.assertIn("Requested, no answer yet: message-tags", text)

    def test_caps_with_a_name_answers_for_that_one(self):
        client = self.client()
        client.enabled_caps.add("echo-message")
        client.cmd_caps(["caps", "Echo-Message"])
        self.assertEqual(client.shown, ["echo-message: enabled\n"])

    def test_the_typed_command_reaches_it(self):
        import asyncio
        client = self.client()
        client.enabled_caps.add("batch")
        client.current_channel = "#x"
        asyncio.run(client.command_parser("/caps batch"))
        self.assertEqual(client.shown, ["batch: enabled\n"])

    def test_caps_is_a_known_command(self):
        from rudechat4.Components.rude_input_filters import COMMAND_LIST
        self.assertIn("caps", COMMAND_LIST)


if __name__ == "__main__":
    unittest.main()
