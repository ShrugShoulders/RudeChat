"""The process must end after the window closes, even when a thread is stuck."""
import logging
import threading
import unittest

from rudechat4.Util import exit_guard


class ExitGuard(unittest.TestCase):
    def test_a_stuck_thread_is_named(self):
        stop = threading.Event()
        stuck = threading.Thread(target=stop.wait, name="stuck-lookup")
        stuck.start()
        self.addCleanup(stuck.join)
        self.addCleanup(stop.set)
        self.assertIn("stuck-lookup", exit_guard.blocking_threads())

    def test_daemon_threads_and_this_one_do_not_count(self):
        stop = threading.Event()
        quiet = threading.Thread(target=stop.wait, name="quiet", daemon=True)
        quiet.start()
        self.addCleanup(stop.set)
        names = exit_guard.blocking_threads()
        self.assertNotIn("quiet", names)
        self.assertNotIn(threading.current_thread().name, names)

    def test_it_ends_the_process_with_the_same_code_and_logs_why(self):
        stop = threading.Event()
        stuck = threading.Thread(target=stop.wait, name="stuck-lookup")
        stuck.start()
        self.addCleanup(stuck.join)
        self.addCleanup(stop.set)
        ended, waited = [], []
        done = threading.Event()

        def hard_exit(code):
            ended.append(code)
            done.set()

        with self.assertLogs(level=logging.WARNING) as logged:
            guard = exit_guard.start(3, grace=7, hard_exit=hard_exit, wait=waited.append)
            self.assertTrue(done.wait(5))
            guard.join(5)
        self.assertEqual((ended, waited), ([3], [7]))
        text = "\n".join(logged.output)
        self.assertIn("stuck-lookup", text)
        self.assertIn("7 seconds", text)

    def test_the_guard_is_a_daemon_so_a_normal_exit_is_not_held_up(self):
        release = threading.Event()
        guard = exit_guard.start(0, hard_exit=lambda code: None, wait=lambda seconds: release.wait(5))
        self.addCleanup(guard.join)
        self.addCleanup(release.set)
        self.assertTrue(guard.daemon)


if __name__ == "__main__":
    unittest.main()
