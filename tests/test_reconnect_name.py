"""The reconnect messages name the server in full, dots and all."""
import asyncio
import unittest
from unittest import mock

try:
    from rudechat4.Client import client_connection
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class ReconnectName(unittest.TestCase):
    def test_a_name_with_a_dot_is_not_cut(self):
        client = make_client(server_name="irc.example", server="irc.example")
        client.gui = mock.Mock()
        client.disconnect_requested = False
        messages = []
        client.add_server_message = lambda text, in_view=False, into=messages: into.append(text)
        client.show_text = lambda *args, **kwargs: None
        client.reset_state = lambda: None

        attempts = []

        async def fail(name):
            attempts.append(name)
            if len(attempts) == 12:   # Far past where it used to give up
                client.disconnect_requested = True
            raise OSError("down")

        client.connect = fail
        client.shutdown_connection = mock.AsyncMock()
        with mock.patch.object(client_connection.asyncio, "sleep", mock.AsyncMock()):
            asyncio.run(client.reconnect("irc.example"))
        text = "".join(messages)
        self.assertIn("Server irc.example Disconnected", text)
        self.assertEqual(len(attempts), 12)
        self.assertIn("Attempt 12 in 300 seconds", text)


if __name__ == "__main__":
    unittest.main()
