"""Only one RudeChat per settings folder; a second launch brings the first forward; a crash leaves no stuck lock."""
import os
import subprocess
import sys
import tempfile
import threading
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

    def launch(self, instance):
        """``acquire`` for a second copy. Another process would answer from its own event loop; here the first copy
        shares this thread, and on Windows a named pipe is not served while this thread sits in a blocking wait. So
        the second copy waits on another thread while this one keeps its event loop turning."""
        result = []
        worker = threading.Thread(target=lambda: result.append(instance.acquire()))
        worker.start()
        while worker.is_alive():
            QTest.qWait(10)
        worker.join()
        return result[0]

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
        self.assertEqual(self.launch(second), si.HANDED_OFF)
        QTest.qWait(300)
        self.assertEqual(shown, [True])

    def test_each_launch_asks_again(self):
        first = self.copy()
        shown = []
        first.activated.connect(lambda: shown.append(True))
        first.acquire()
        for _ in range(2):
            self.assertEqual(self.launch(self.copy()), si.HANDED_OFF)
            QTest.qWait(200)
        self.assertEqual(len(shown), 2)

    def test_a_held_lock_with_no_one_listening_is_blocked(self):
        first = self.copy()
        first.acquire()
        first.server.close()   # Still holds the lock, but answers nobody
        self.assertEqual(self.launch(self.copy()), si.BLOCKED)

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

    def test_the_socket_name_follows_the_folder(self):
        self.assertEqual(si.socket_name("/a/b"), si.socket_name("/a/b/"))
        self.assertNotEqual(si.socket_name("/a/b"), si.socket_name("/a/c"))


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
