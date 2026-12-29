"""Join, part, kick, quit, nick, mode and netsplit lines start with the time, as messages do. No network."""
import re
import unittest
from datetime import datetime, timedelta, timezone

import irctokens

from test_capabilities import make_client, RudeChatClient

STAMP = re.compile(r"\[(\d\d-\d\d )?\d\d:\d\d:\d\d\] ")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class EventStamp(unittest.TestCase):
    def client(self, on=True):
        return make_client(use_time_stamp=on)

    def test_nothing_with_time_stamps_off(self):
        self.assertEqual(self.client(on=False).event_stamp(), "")

    def test_the_time_now_without_a_server_time(self):
        self.assertRegex(self.client().event_stamp(irctokens.tokenise(":a!u@h JOIN #x")), r"^\[\d\d:\d\d:\d\d\] $")

    def test_the_servers_time_is_used_and_an_older_day_is_dated(self):
        when = datetime.now(timezone.utc) - timedelta(days=3)
        line = f"@time={when.strftime('%Y-%m-%dT%H:%M:%S.000Z')} :a!u@h JOIN #x"
        self.assertEqual(self.client().event_stamp(irctokens.tokenise(line)),
                         when.astimezone().strftime("[%m-%d %H:%M:%S] "))


if __name__ == "__main__":
    unittest.main()
