"""The chat view is left alone while a server registers, and ends with one "<server>: Connected" line.
No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import types
import unittest

import test_sasl_client as sasl
from test_capabilities import RudeChatClient


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ConnectedLine(unittest.TestCase):
    def client(self, displayed=True):
        client = sasl.make_client(server_name="libera", nickname="bob", motd_dict={}, motd_lines=[],
                                  znc_connection=False, sasl_enabled=False, use_nickserv_auth=False,
                                  use_auto_join=False, sasl_gave_up=False, registering=False, server="irc.example.net", port=6697,
                                  mode_to_symbol={"o": "@", "v": "+"}, chanmodes={"list": [], "parameter": [], "setting": [], "no_parameter": []})
        del client.show_text  # The real one, so what reaches the screen is what the test sees
        client.add_server_message = types.MethodType(RudeChatClient.add_server_message, client)
        client.highlight_server = lambda **kwargs: None
        client.screen = []
        client.gui = types.SimpleNamespace(
            irc_client=client if displayed else None, showing_startup=False, scroll_on_channel_click=lambda: None,
            insert_text_widget=client.screen.append, clear_text_widget=lambda: client.screen.append("CLEARED"),
            show_startup_art=lambda: client.screen.append("ART"), update_nick_channel_label=lambda: None,
            text_field=types.SimpleNamespace(setEnabled=lambda on: None, setFocus=lambda: None, setPlaceholderText=lambda text: None),
            master=types.SimpleNamespace(chat_upload_file_action=types.SimpleNamespace(setEnabled=lambda on: None)))
        async def monitor_start():
            pass
        client.monitor_start = monitor_start
        return client

    def register(self, client, *lines, closes=False):
        chunks = [("".join(line + "\r\n" for line in lines)).encode(), b""]

        class Reader:
            async def read(self, size):
                return chunks.pop(0)

        client.reader = Reader()
        if closes:  # The script ends by closing the connection
            with self.assertRaises(ConnectionError):
                asyncio.run(client._await_welcome_message())
        else:
            asyncio.run(client._await_welcome_message())

    FINISH = (":srv 001 bob :Welcome", ":srv 005 bob CHANTYPES=# :are supported", ":srv 375 bob :- MOTD -",
              ":srv 372 bob :- Be kind -", ":srv 376 bob :End of MOTD")

    def test_the_view_shows_only_the_connected_line(self):
        client = self.client()
        self.register(client, *self.FINISH)
        self.assertEqual(client.screen, ["libera: Connected\n"])

    def test_nothing_is_cleared_and_no_art_is_drawn(self):
        client = self.client()
        self.register(client, *self.FINISH)
        self.assertNotIn("CLEARED", client.screen)
        self.assertNotIn("ART", client.screen)

    def test_the_servers_text_is_kept_in_its_tab(self):
        client = self.client()
        self.register(client, *self.FINISH)
        tab = client.motd_dict["libera"]
        self.assertIn("Be kind", tab)
        self.assertTrue(tab.endswith("libera: Connected\n"))

    def test_a_server_that_is_not_on_screen_shows_nothing(self):
        client = self.client(displayed=False)
        self.register(client, *self.FINISH)
        self.assertEqual(client.screen, [])
        self.assertTrue(client.motd_dict["libera"].endswith("libera: Connected\n"))

    def test_the_view_is_normal_again_once_registration_ends(self):
        client = self.client()
        self.register(client, *self.FINISH)
        self.assertFalse(client.registering)
        client.show_text("later\n")
        self.assertEqual(client.screen[-1], "later\n")

    def test_a_failed_registration_leaves_the_view_normal(self):
        client = self.client()
        self.register(client, ":srv 001 bob :Welcome", closes=True)
        self.assertFalse(client.registering)
        self.assertNotIn("libera: Connected\n", client.screen)


    def test_every_servers_line_goes_under_the_splash_while_it_is_the_start_up_screen(self):
        first, second = self.client(), self.client()
        second.server_name = "oftc"
        for client in (first, second):
            client.gui = first.gui  # One window
        first.gui.showing_startup = True
        first.gui.irc_client = first  # Only the first server is selected
        self.register(first, *self.FINISH)
        self.register(second, *self.FINISH)
        self.assertEqual(first.screen, ["libera: Connected\n", "oftc: Connected\n"])
        self.assertIn("oftc: Connected", second.motd_dict["oftc"])

    def test_once_the_view_has_moved_on_only_the_selected_server_writes_to_it(self):
        first, second = self.client(), self.client()
        second.server_name = "oftc"
        for client in (first, second):
            client.gui = first.gui
        first.gui.irc_client = first
        self.register(first, *self.FINISH)
        self.register(second, *self.FINISH)
        self.assertEqual(first.screen, ["libera: Connected\n"])
