"""An error that escapes a Qt slot is logged and the program goes on; Quit in the tray menu needs no client."""
import logging
import os
import subprocess
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from rudechat4.Util import error_hook

SRC = str(Path(__file__).resolve().parent.parent / "src")


class Hooks(unittest.TestCase):
    def test_an_unhandled_error_is_logged_with_its_traceback(self):
        try:
            raise RuntimeError("slot failed")
        except RuntimeError:
            info = sys.exc_info()
        with self.assertLogs(level=logging.ERROR) as logged:
            error_hook.log_unhandled(*info)
        self.assertIn("slot failed", logged.output[0])
        self.assertIn("Traceback", logged.output[0])

    def test_ctrl_c_is_left_to_python(self):
        with mock.patch.object(sys, "__excepthook__") as default:
            error_hook.log_unhandled(KeyboardInterrupt, KeyboardInterrupt(), None)
        default.assert_called_once()

    def test_a_thread_error_names_the_thread(self):
        args = types.SimpleNamespace(exc_type=ValueError, exc_value=ValueError("bad"), exc_traceback=None,
                                     thread=types.SimpleNamespace(name="lookup"))
        with self.assertLogs(level=logging.ERROR) as logged:
            error_hook.log_unhandled_in_thread(args)
        self.assertIn("lookup", logged.output[0])

    def test_a_thread_that_exits_on_purpose_is_not_logged(self):
        args = types.SimpleNamespace(exc_type=SystemExit, exc_value=SystemExit(), exc_traceback=None, thread=None)
        with self.assertNoLogs(level=logging.ERROR):
            error_hook.log_unhandled_in_thread(args)

    def test_install_sets_both_hooks(self):
        old = sys.excepthook, threading.excepthook
        self.addCleanup(lambda: (setattr(sys, "excepthook", old[0]), setattr(threading, "excepthook", old[1])))
        error_hook.install()
        self.assertIs(sys.excepthook, error_hook.log_unhandled)
        self.assertIs(threading.excepthook, error_hook.log_unhandled_in_thread)


SCRIPT = """
import sys
sys.path.insert(0, {src!r})
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
app = QApplication([])
if {hook}:
    from rudechat4.Util import error_hook
    error_hook.install()
def boom():
    raise RuntimeError("slot failed")
QTimer.singleShot(0, boom)
QTimer.singleShot(300, app.quit)
print("exec returned", app.exec())
"""


class ARaisingSlot(unittest.TestCase):
    def run_script(self, hook):
        try:
            import PyQt6  # noqa: F401
        except ImportError:
            self.skipTest("PyQt6 is not available")
        return subprocess.run([sys.executable, "-c", SCRIPT.format(src=SRC, hook=hook)], capture_output=True,
                              text=True, timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})

    def test_it_does_not_end_the_program_once_the_hook_is_installed(self):
        result = self.run_script(True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("exec returned 0", result.stdout)

    def test_without_the_hook_it_does(self):   # Why the hook is there
        result = self.run_script(False)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("exec returned", result.stdout)


class TrayQuit(unittest.TestCase):
    def test_quit_needs_no_client(self):
        try:
            from rudechat4.GUI.gui_tray import TrayMixin
        except ImportError:
            self.skipTest("PyQt6 is not available")
        calls = []
        gui = types.SimpleNamespace(irc_client=None, restore_from_tray=lambda: calls.append("restore"),
                                    client_shutdown=lambda message=None: calls.append(("shutdown", message)))
        TrayMixin.quit_from_tray(gui)
        self.assertEqual(calls, ["restore", ("shutdown", "Client Quit")])


if __name__ == "__main__":
    unittest.main()
