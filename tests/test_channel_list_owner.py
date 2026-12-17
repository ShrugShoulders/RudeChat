"""The /list window holds one server's channels: the one the command was run on."""
import asyncio
import types
import unittest
from unittest import mock

try:
    from rudechat4.GUI import gui_windows
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class ChannelListOwner(unittest.TestCase):
    def setUp(self):
        self.gui = gui = gui_windows.WindowsMixin()
        gui.master, gui.download_channel_list, gui.channel_list_client = None, {"#old": {}}, None
        patcher = mock.patch.object(gui_windows, "ChannelListWindow")
        self.window = patcher.start().return_value
        self.window.update_channel_info = mock.AsyncMock()
        self.addCleanup(patcher.stop)

    def reply(self, client, channel):
        client.gui = self.gui
        asyncio.run(client.prtcl_322(types.SimpleNamespace(params=["me", channel, "3", "topic"])))

    def test_a_new_list_starts_empty_and_takes_only_its_own_server(self):
        asked, other = make_client(server_name="A"), make_client(server_name="B")
        self.gui.show_channel_list_window(asked)
        self.reply(asked, "#mine")
        self.reply(other, "#theirs")
        self.assertEqual(list(self.gui.download_channel_list), ["#mine"])
        self.assertIs(self.gui.channel_list_client, asked)
        self.window.update_channel_info.assert_awaited_once_with("#mine", "3", "topic")

    def test_a_second_list_closes_the_first_window(self):
        client = make_client(server_name="A")
        self.gui.show_channel_list_window(client)
        self.gui.show_channel_list_window(client)
        self.window.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
