"""Check that overlapping saves of a small list file leave one complete version. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

from rudechat4.Util.atomic_write import write_text_atomically

try:
    from rudechat4 import rude_client
    from rudechat4.rude_client import RudeChatClient
except ImportError as e:  # PyQt6 or another GUI dependency is missing.
    RudeChatClient = None
    IMPORT_ERROR = e


class Directory(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def path(self, name="list.txt"):
        return os.path.join(self.dir, name)

    def read(self, name="list.txt"):
        with open(self.path(name), encoding="utf-8") as f:
            return f.read()


class AtomicWrite(Directory):
    def test_the_text_is_written(self):
        asyncio.run(write_text_atomically(self.path(), "a\nb\n"))
        self.assertEqual(self.read(), "a\nb\n")

    def test_an_existing_file_is_replaced(self):
        asyncio.run(write_text_atomically(self.path(), "one\ntwo\nthree\n"))
        asyncio.run(write_text_atomically(self.path(), "x\n"))
        self.assertEqual(self.read(), "x\n")

    def test_a_shorter_save_after_a_longer_one_leaves_no_tail(self):
        async def run():
            await asyncio.gather(write_text_atomically(self.path(), "alice\nbob\ncarol\ndave\n" * 50),
                                 write_text_atomically(self.path(), "erin\n"))
        asyncio.run(run())
        self.assertEqual(self.read(), "erin\n")

    def test_many_overlapping_saves_end_with_the_last_one_and_leave_no_temporary_files(self):
        async def run():
            await asyncio.gather(*(write_text_atomically(self.path(), f"line {n}\n" * (n + 1)) for n in range(30)))
        asyncio.run(run())
        self.assertEqual(self.read(), "line 29\n" * 30)
        self.assertEqual(os.listdir(self.dir), ["list.txt"])

    def test_a_failed_save_keeps_the_old_file_and_removes_the_temporary_one(self):
        asyncio.run(write_text_atomically(self.path(), "old\n"))
        with mock.patch("rudechat4.Util.atomic_write.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                asyncio.run(write_text_atomically(self.path(), "new\n"))
        self.assertEqual(self.read(), "old\n")
        self.assertEqual(os.listdir(self.dir), ["list.txt"])

    def test_a_failed_save_does_not_block_the_next_one(self):
        async def run():
            with mock.patch("rudechat4.Util.atomic_write.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    await write_text_atomically(self.path(), "bad\n")
            await write_text_atomically(self.path(), "good\n")
        asyncio.run(run())
        self.assertEqual(self.read(), "good\n")


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class ListSaves(Directory):
    def client(self):
        client = RudeChatClient.__new__(RudeChatClient)
        client.server = "irc.example.net"
        client.server_name = "Example"
        client.dm_list = []
        client.ignore_list = []
        return client

    def saving(self):
        return mock.patch.object(rude_client, "G_CONFIG_DIR", self.dir)

    def test_opening_and_closing_chats_at_once_leaves_the_final_list(self):
        client = self.client()
        client.dm_list = [f"user{n}" for n in range(300)]

        async def run():
            first = asyncio.create_task(client.save_dm_list())      # What open_dm and close_dm do.
            await asyncio.sleep(0.005)                              # The first save is part-way through.
            client.dm_list = ["erin"]
            second = asyncio.create_task(client.save_dm_list())
            await asyncio.gather(first, second)

        with self.saving():
            asyncio.run(run())
        self.assertEqual(self.read("Example_open_dms.txt"), "erin\n")

    def test_a_save_writes_the_list_as_it_was_when_asked(self):
        client = self.client()
        client.dm_list = ["alice"]

        async def run():
            task = asyncio.create_task(client.save_dm_list())
            await asyncio.sleep(0)
            client.dm_list.append("bob")
            await task

        with self.saving():
            asyncio.run(run())
        self.assertEqual(self.read("Example_open_dms.txt"), "alice\n")

    def test_two_ignore_saves_at_once_raise_nothing(self):
        client = self.client()
        client.ignore_list = ["*!*@bad.host"]

        async def run():
            await asyncio.gather(*(client.save_ignore_list() for _ in range(10)))

        with self.saving():
            asyncio.run(run())
        self.assertEqual(self.read("Example_ignore_list.txt"), "*!*@bad.host\n")
        self.assertEqual(sorted(os.listdir(self.dir)), ["Example_ignore_list.txt"])


if __name__ == "__main__":
    unittest.main()
