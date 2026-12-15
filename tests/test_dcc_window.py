"""Check the DCC transfers window against a real manager, with no display. Needs PyQt6.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication
    from rudechat4.GUI.dcc_window import DccWindow
    from rudechat4.Client.rude_dcc import DccManager
    from rudechat4.Util.dcc import DccSettings
    IMPORT_ERROR = None
except ImportError as e:  # PyQt6 is not installed
    IMPORT_ERROR = e


class Host:
    def __init__(self):
        self.said = []

    async def send_ctcp(self, nick, text, notice=False):
        pass

    def say(self, text):
        self.said.append(text)

    def changed(self):
        pass

    def chat_opened(self, nick):
        pass

    def chat_line(self, nick, text, action):
        pass

    def chat_closed(self, nick):
        pass

    def local_address(self):
        return None


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self):
        host = Host()
        manager = DccManager(host, DccSettings(download_folder="/nonexistent/dcc"))
        client = types.SimpleNamespace(server_name="Example", dcc=manager, shown=[], loop=None)
        client.show_text = lambda text, store=True: client.shown.append(text)
        gui = types.SimpleNamespace(clients={"Example": client}, irc_client=client)
        return DccWindow(gui), client, manager

    def test_it_lists_an_offer_and_enables_the_right_buttons(self):
        async def go():
            window, client, manager = self.make()
            await manager.offer_received("bob", "SEND photo.jpg 134744072 50000 2048")
            window.refresh()
            self.assertEqual(window.table.rowCount(), 1)
            row = [window.table.item(0, c).text() for c in range(window.table.columnCount())]
            self.assertEqual(row[:7], ["1", "Example", "bob", "Download", "photo.jpg", "2.0 KB", "0%"])
            self.assertEqual(row[8], "Waiting for you")
            window.table.selectRow(0)
            self.assertTrue(window.accept_button.isEnabled())
            self.assertTrue(window.decline_button.isEnabled())
            self.assertFalse(window.cancel_button.isEnabled())
            self.assertFalse(window.clear_button.isEnabled())
            self.assertIn("1 offer(s) waiting", window.note.text())
        asyncio.run(go())

    def test_declining_updates_the_row(self):
        async def go():
            window, client, manager = self.make()
            await manager.offer_received("bob", "SEND photo.jpg 134744072 50000 2048")
            window.refresh()
            window.table.selectRow(0)
            window.decline_selected()
            self.assertEqual(manager.list()[0].state, "rejected")
            self.assertEqual(window.table.item(0, 8).text(), "Declined: You declined.")
            self.assertTrue(window.clear_button.isEnabled())
            window.clear_finished()
            self.assertEqual(window.table.rowCount(), 0)
        asyncio.run(go())

    def test_accepting_an_expired_offer_shows_the_reason(self):
        window, client, manager = self.make()
        asyncio.run(self._accept_expired(client, window, manager))
        self.assertTrue(any("not waiting" in text for text in client.shown))

    async def _accept_expired(self, client, window, manager):
        client.loop = asyncio.get_running_loop()
        await manager.offer_received("bob", "SEND photo.jpg 134744072 50000 2048")
        transfer = manager.list()[0]
        manager._set_state(transfer, "expired", "x")
        window.run(client, manager.accept(transfer.id))
        await asyncio.sleep(0.05)

    def test_an_empty_window_has_nothing_enabled(self):
        window, client, manager = self.make()
        window.refresh()
        self.assertEqual(window.table.rowCount(), 0)
        self.assertFalse(window.accept_button.isEnabled())
        self.assertFalse(window.clear_button.isEnabled())

    def test_a_server_without_dcc_is_skipped(self):
        window, client, manager = self.make()
        window.gui.clients["Other"] = types.SimpleNamespace(server_name="Other", dcc=None)
        window.refresh()
        self.assertEqual(window.table.rowCount(), 0)


if __name__ == "__main__":
    unittest.main()
