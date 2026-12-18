import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PyQt6.QtCore import Qt
    from rudechat4.__main__ import Window
    from rudechat4.rude_gui import RudeGui
except ImportError:  # GUI dependencies are missing
    Window = None


class FakeEvent:
    def __init__(self, spontaneous):
        self._spontaneous = spontaneous
        self.accepted = None

    def spontaneous(self):
        return self._spontaneous

    def accept(self):
        self.accepted = True

    def ignore(self):
        self.accepted = False


class FakeGui:
    def __init__(self, minimize_to_tray, shutting_down=False):
        self.minimize_to_tray = minimize_to_tray
        self.shutting_down = shutting_down
        self.calls = []

    def send_to_tray(self):
        self.calls.append("tray")

    def client_shutdown(self):
        self.calls.append("shutdown")


@unittest.skipIf(Window is None, "GUI dependencies are missing")
class DockReopen(unittest.TestCase):
    def activate(self, state, visible=False, shutting_down=False):
        calls = []
        gui = SimpleNamespace(shutting_down=shutting_down, restore_from_tray=lambda: calls.append("restore"))
        Window.app_state_changed(SimpleNamespace(gui=gui, isVisible=lambda: visible), state)
        return calls

    def test_activating_the_app_brings_back_a_hidden_window(self):
        self.assertEqual(self.activate(Qt.ApplicationState.ApplicationActive), ["restore"])

    def test_a_window_already_on_screen_is_left_alone(self):
        self.assertEqual(self.activate(Qt.ApplicationState.ApplicationActive, visible=True), [])

    def test_losing_focus_does_nothing(self):
        self.assertEqual(self.activate(Qt.ApplicationState.ApplicationInactive), [])

    def test_a_window_closing_for_good_is_not_brought_back(self):
        self.assertEqual(self.activate(Qt.ApplicationState.ApplicationActive, shutting_down=True), [])


@unittest.skipIf(Window is None, "GUI dependencies are missing")
class CloseEvent(unittest.TestCase):
    def close(self, gui, spontaneous):
        window = SimpleNamespace(gui=gui)
        event = FakeEvent(spontaneous)
        Window.closeEvent(window, event)
        return event.accepted

    def test_close_button_hides_to_the_tray(self):
        gui = FakeGui(minimize_to_tray=True)
        self.assertFalse(self.close(gui, spontaneous=True))
        self.assertEqual(gui.calls, ["tray"])

    def test_a_quit_from_the_system_runs_the_normal_shutdown(self):
        gui = FakeGui(minimize_to_tray=True)
        self.assertFalse(self.close(gui, spontaneous=False))
        self.assertEqual(gui.calls, ["shutdown"])

    def test_close_button_with_the_tray_off_runs_the_normal_shutdown(self):
        gui = FakeGui(minimize_to_tray=False)
        self.assertFalse(self.close(gui, spontaneous=True))
        self.assertEqual(gui.calls, ["shutdown"])

    def test_the_window_closes_once_the_shutdown_has_finished(self):
        gui = FakeGui(minimize_to_tray=False, shutting_down=True)
        self.assertTrue(self.close(gui, spontaneous=False))
        self.assertEqual(gui.calls, [])

    def test_without_a_gui_the_window_just_closes(self):
        self.assertTrue(self.close(None, spontaneous=True))


@unittest.skipIf(Window is None, "GUI dependencies are missing")
class SendToTray(unittest.TestCase):
    def gui(self, available, minimize=True):
        calls = []
        master = SimpleNamespace(hide=lambda: calls.append("hide"), showMinimized=lambda: calls.append("minimize"))
        notifier = SimpleNamespace(notify=lambda *a, **k: calls.append("message"))
        return SimpleNamespace(minimize_to_tray=minimize, master=master, notifier=notifier, iconed=False,
                               tray_available=lambda: available), calls

    def test_with_a_tray_the_window_is_hidden(self):
        gui, calls = self.gui(available=True)
        RudeGui.send_to_tray(gui)
        self.assertEqual(calls, ["message", "hide"])
        self.assertTrue(gui.iconed)

    def test_without_a_tray_the_window_is_minimised_not_hidden(self):
        gui, calls = self.gui(available=False)
        RudeGui.send_to_tray(gui)
        self.assertEqual(calls, ["minimize"])
        self.assertFalse(gui.iconed)

    def test_nothing_happens_when_minimising_to_the_tray_is_off(self):
        gui, calls = self.gui(available=True, minimize=False)
        RudeGui.send_to_tray(gui)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
