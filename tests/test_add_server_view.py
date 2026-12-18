"""A server added while running joins the drop-down without taking over the view."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QComboBox
    from rudechat4.GUI.gui_servers import ServersMixin
except ImportError:  # GUI dependencies are missing
    ServersMixin = None


@unittest.skipIf(ServersMixin is None, "PyQt6 is not available")
class AddingAServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_only_the_first_server_is_selected(self):
        gui = ServersMixin()
        gui.clients, gui.server_selector_box = {}, QComboBox()
        gui.select_first_server = mock.Mock()
        gui.showing_startup = False
        changes = []
        gui.server_selector_box.currentIndexChanged.connect(changes.append)
        gui.add_client("a", object())
        gui.add_client("b", object())
        gui.server_selector_box.setItemText(1, "b - 12ms")
        gui.server_selector_box.setCurrentIndex(1)
        changes.clear()
        gui.add_client("c", object())
        gui.select_first_server.assert_called_once_with(keep_view=False)
        self.assertEqual(changes, [])
        self.assertEqual([gui.server_selector_box.itemText(i) for i in range(3)], ["a", "b - 12ms", "c"])
        self.assertEqual(gui.server_selector_box.currentIndex(), 1)


@unittest.skipIf(ServersMixin is None, "PyQt6 is not available")
class StartingUp(unittest.TestCase):
    def start(self, showing_startup):
        import asyncio
        from unittest import mock
        from rudechat4.Client import init_clients
        app = mock.Mock(showing_startup=showing_startup)

        async def add(*args, **kwargs):
            pass

        app.init_client_with_config = add
        with mock.patch.object(init_clients.config_store, "server_names", return_value=["a", "b"]):
            asyncio.run(init_clients.initialize_clients(app))
        return app

    def test_the_start_up_screen_is_kept_when_the_first_server_is_selected(self):
        self.start(True).select_first_server.assert_called_once_with(keep_view=True)

    def test_a_view_that_has_moved_on_is_redrawn(self):
        self.start(False).select_first_server.assert_called_once_with(keep_view=False)


if __name__ == "__main__":
    unittest.main()
