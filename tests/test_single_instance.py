"""Only one RudeChat per settings folder; a second launch brings the first forward; a crash leaves no stuck lock."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    from rudechat4.Util import single_instance as si
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e

SRC = str(Path(__file__).resolve().parent.parent / "src")


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class OneCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def copy(self):
        instance = si.SingleInstance(self.folder)
        self.addCleanup(instance.release)
        return instance

    def test_the_first_copy_starts(self):
        self.assertEqual(self.copy().acquire(), si.STARTED)
        self.assertTrue((Path(self.folder) / si.LOCK_NAME).exists())

    def test_a_second_copy_is_handed_off_and_the_first_is_told_to_show(self):
        first, second = self.copy(), self.copy()
        shown = []
        first.activated.connect(lambda: shown.append(True))
        self.assertEqual(first.acquire(), si.STARTED)
        self.assertEqual(second.acquire(), si.HANDED_OFF)
        QTest.qWait(300)
        self.assertEqual(shown, [True])

    def test_each_launch_asks_again(self):
        first = self.copy()
        shown = []
        first.activated.connect(lambda: shown.append(True))
        first.acquire()
        for _ in range(2):
            self.assertEqual(self.copy().acquire(), si.HANDED_OFF)
            QTest.qWait(200)
        self.assertEqual(len(shown), 2)

    def test_a_held_lock_with_no_one_listening_is_blocked(self):
        first = self.copy()
        first.acquire()
        first.stop_listening()   # Still holds the lock, but nothing listens on its port any more
        self.assertEqual(self.copy().acquire(), si.BLOCKED)

    def test_a_port_file_left_by_a_crash_that_nothing_answers_is_blocked(self):
        import socket
        first = self.copy()
        first.acquire()
        first.stop_listening()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            dead_port = probe.getsockname()[1]   # Free again once the probe closes
        (Path(self.folder) / si.PORT_NAME).write_text(f"{dead_port} sometoken\n")
        self.assertEqual(self.copy().acquire(), si.BLOCKED)

    def test_releasing_lets_the_next_copy_start(self):
        first = self.copy()
        first.acquire()
        first.release()
        first.release()   # Twice is fine
        self.assertEqual(self.copy().acquire(), si.STARTED)

    def test_another_settings_folder_is_not_blocked(self):
        self.copy().acquire()
        with tempfile.TemporaryDirectory() as other:
            instance = si.SingleInstance(other)
            self.assertEqual(instance.acquire(), si.STARTED)
            instance.release()

    def test_the_port_file_is_private_and_removed_on_release(self):
        first = self.copy()
        first.acquire()
        port_file = Path(self.folder) / si.PORT_NAME
        self.assertTrue(port_file.exists())
        if os.name == "posix":
            self.assertEqual(port_file.stat().st_mode & 0o077, 0)
        first.release()
        self.assertFalse(port_file.exists())

    def test_a_wrong_token_is_not_answered_and_shows_nothing(self):
        import socket
        first = self.copy()
        shown = []
        first.activated.connect(lambda: shown.append(True))
        first.acquire()
        port = int((Path(self.folder) / si.PORT_NAME).read_text().split()[0])
        with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
            connection.sendall(b"show nottherightone\n")
            self.assertEqual(connection.recv(16), b"")
        QTest.qWait(200)
        self.assertEqual(shown, [])

    def test_nothing_imports_qtnetwork(self):
        """PyInstaller's QtNetwork hook needs libgssapi_krb5, which minimal systems (the Gentoo image) lack."""
        found = [str(path) for path in Path(SRC).rglob("*.py") if any(line.lstrip().startswith(("import", "from")) and "QtNetwork" in line
                          for line in path.read_text(encoding="utf-8").splitlines())]
        self.assertEqual(found, [])


CRASHER = """
import sys, time
sys.path.insert(0, {src!r})
from PyQt6.QtWidgets import QApplication
app = QApplication([])
from rudechat4.Util import single_instance as si
instance = si.SingleInstance({folder!r})   # Kept: a lock is given up when its object goes
print(instance.acquire(), flush=True)
time.sleep(60)
"""


@unittest.skipIf(IMPORT_ERROR is not None or sys.platform == "win32", "needs PyQt6 and a POSIX kill")
class AfterACrash(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_a_killed_copy_does_not_lock_the_user_out(self):
        with tempfile.TemporaryDirectory() as folder:
            process = subprocess.Popen([sys.executable, "-c", CRASHER.format(src=SRC, folder=folder)],
                                       stdout=subprocess.PIPE, text=True,
                                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
            self.addCleanup(process.wait)
            self.assertEqual(process.stdout.readline().strip(), si.STARTED)
            # While it runs, a second launch is turned away
            running = si.SingleInstance(folder)
            self.assertEqual(running.acquire(), si.HANDED_OFF)
            process.kill()
            process.wait()
            self.assertTrue((Path(folder) / si.LOCK_NAME).exists())   # The dead copy left its lock behind
            after = si.SingleInstance(folder)
            self.assertEqual(after.acquire(), si.STARTED)
            after.release()
            running.release()
            process.stdout.close()


if __name__ == "__main__":
    unittest.main()
