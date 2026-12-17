"""The /kick confirmation names a reason only when there is one."""
import asyncio
import unittest
from unittest import mock

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class KickMessage(unittest.TestCase):
    def test_with_and_without_a_reason(self):
        client = make_client()
        shown = []
        client.show_text = lambda message, store=True: shown.append(message)
        client.send_message = mock.AsyncMock()
        asyncio.run(client.cmd_kick(["/kick", "bob", "#a"]))
        asyncio.run(client.cmd_kick(["/kick", "bob", "#a", "too", "loud"]))
        self.assertEqual(shown, ["Kicked bob from #a\n", "Kicked bob from #a for too loud\n"])


if __name__ == "__main__":
    unittest.main()
