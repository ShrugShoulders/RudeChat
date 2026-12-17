"""spawn keeps a task alive and logs what it raises. No network and no GUI window."""
import asyncio
import gc
import pathlib
import re
import unittest

from rudechat4.Util import background
from rudechat4.Util.background import spawn

SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "rudechat4"


class Spawn(unittest.TestCase):
    def test_a_failure_is_logged_with_the_task_name(self):
        async def boom():
            raise ValueError("kaboom")

        async def main():
            task = spawn(boom(), name="leave_channel")
            await asyncio.wait([task])
            await asyncio.sleep(0)

        with self.assertLogs(level="ERROR") as logs:
            asyncio.run(main())
        text = "\n".join(logs.output)
        self.assertIn("leave_channel", text)
        self.assertIn("kaboom", text)

    def test_success_and_cancel_log_nothing(self):
        async def fine():
            return 1

        async def forever():
            await asyncio.sleep(60)

        async def main():
            a = spawn(fine())
            b = spawn(forever())
            await asyncio.sleep(0)
            b.cancel()
            await asyncio.wait([a, b])
            await asyncio.sleep(0)

        with self.assertNoLogs(level="ERROR"):
            asyncio.run(main())

    def test_the_task_is_kept_until_it_ends(self):
        async def main():
            gate = asyncio.Event()

            async def wait():
                await gate.wait()

            before = len(background._running)
            spawn(wait())  # Nothing else holds it.
            gc.collect()
            self.assertEqual(len(background._running), before + 1)
            gate.set()
            await asyncio.sleep(0.01)
            self.assertEqual(len(background._running), before)

        asyncio.run(main())

    def test_a_given_loop_is_used(self):
        loop = asyncio.new_event_loop()
        self.addCleanup(loop.close)
        ran = []

        async def work():
            ran.append(1)

        task = spawn(work(), loop=loop)
        loop.run_until_complete(task)
        self.assertEqual(ran, [1])

    def test_the_task_is_returned_for_cancelling(self):
        async def main():
            async def forever():
                await asyncio.sleep(60)
            task = spawn(forever(), name="x")
            self.assertEqual(task.get_name(), "x")
            task.cancel()
            await asyncio.wait([task])
            self.assertTrue(task.cancelled())

        asyncio.run(main())


class NoBareCreateTask(unittest.TestCase):
    """The GUI and client start background work through spawn, so a failure always reaches the log."""

    ALLOWED = {"Util/background.py", "Client/rude_dcc.py", "GUI/dcc_window.py",
               "GUI/gui_servers.py", "GUI/gui_shutdown.py"}

    def test_no_fire_and_forget_create_task(self):
        offenders = []
        for path in SRC.rglob("*.py"):
            relative = path.relative_to(SRC).as_posix()
            if relative in self.ALLOWED:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if re.search(r"\.create_task\(", line):
                    offenders.append(f"{relative}:{number}")
        self.assertEqual(offenders, [])

    def test_the_gui_keeps_only_its_two_named_exceptions(self):
        files = [SRC / "rude_gui.py", *sorted((SRC / "GUI").glob("gui_*.py"))]
        text = "\n".join(path.read_text(encoding="utf-8") for path in files)
        calls = [line.strip() for line in text.splitlines() if ".create_task(" in line]
        # The startup connect is held in startup_connects, and the shutdown task is stepped to its end by hand.
        self.assertEqual(len(calls), 2, calls)
        self.assertTrue(any("startup_connect_" in c for c in calls))
        self.assertTrue(any("shutdown_clients" in c for c in calls))


if __name__ == "__main__":
    unittest.main()
