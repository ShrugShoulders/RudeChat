"""Every DCC event is written through the logging module, so it lands in RudeChat4.log. No network beyond loopback."""
import asyncio
import logging
import logging.handlers
import os
import tempfile
import unittest
from unittest import mock

from rudechat4.Client import rude_dcc
from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccError
from test_dcc_transfer import Base, pair, until, run

PUBLIC = "3232235777"


class Logged(Base):
    """Attach a file handler like the one ``configure_logging`` adds to the root logger, and read it back."""
    def setUp(self):
        super().setUp()
        self.log_path = os.path.join(self.dir.name, "RudeChat4.log")
        self.handler = logging.handlers.RotatingFileHandler(self.log_path, encoding="utf-8")
        self.handler.setLevel(logging.INFO)
        self.handler.setFormatter(logging.Formatter("%(levelname)s - %(message)s"))
        self.root = logging.getLogger()
        self.old_level = self.root.level
        self.root.setLevel(logging.DEBUG)
        self.root.addHandler(self.handler)

    def tearDown(self):
        self.root.removeHandler(self.handler)
        self.root.setLevel(self.old_level)
        self.handler.close()
        super().tearDown()

    def text(self):
        self.handler.flush()
        with open(self.log_path, encoding="utf-8") as f:
            return f.read()


class Events(Logged):
    def test_a_whole_transfer_is_in_the_file(self):
        path, data = self.make_file("book.epub", 4000)

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            await bob.accept(bob.waiting_offers()[0].id)
            await until(lambda: not sent.live and not bob.list()[0].live)
        run(go())
        text = self.text()
        for expected in ("DCC [", "new #1 send bob 'book.epub'", "received from", "SEND book.epub", "user accepted",
                         "listening on port", "connecting to 127.0.0.1", "-> done"):
            self.assertIn(expected, text)

    def test_a_refused_offer_is_a_warning_with_the_reason(self):
        async def go():
            _, bob = pair(self.dir.name, max_file_mb=1)
            await bob.offer_received("alice", f"SEND big.bin {PUBLIC} 50000 {5 * 1024 * 1024}")
        run(go())
        self.assertRegex(self.text(), r"WARNING - DCC \[.*\] refused SEND from alice: .*MB limit")

    def test_a_failed_transfer_is_a_warning(self):
        async def go():
            _, bob = pair(self.dir.name)
            await bob.offer_received("alice", f"SEND a.bin {PUBLIC} 50000 10")
            with mock.patch.object(rude_dcc.DccManager, "_receive", new=_fail):
                await bob.accept(bob.waiting_offers()[0].id)
                await until(lambda: not bob.list()[0].live)
        run(go())
        text = self.text()
        self.assertIn("WARNING - DCC", text)
        self.assertIn("failed: it broke", text)

    def test_a_dropped_flood_and_bad_offers_are_logged(self):
        async def go():
            _, bob = pair(self.dir.name, offer_limits=True)
            await bob.offer_received("alice", "NONSENSE")
            for n in range(8):
                await bob.offer_received("carol", f"SEND f{n}.txt {PUBLIC} 50000 10")
            bob.shutdown()
        run(go())
        text = self.text()
        self.assertIn("could not read an offer from alice", text)
        self.assertIn("dropped an offer from carol", text)
        self.assertIn("shutting down", text)

    def test_auto_accept_and_accept_all_are_logged(self):
        async def go():
            _, bob = pair(self.dir.name)
            await bob.offer_received("alice", f"SEND a.txt {PUBLIC} 50000 10")
            with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
                bob.accept_all()
                bob.trust("alice")
                bob.untrust("alice")
                bob.shutdown()
        run(go())
        text = self.text()
        for expected in ("accept all: 1 file(s)", "auto-accept turned on for alice", "auto-accept turned off for alice"):
            self.assertIn(expected, text)

    def test_what_the_user_is_told_is_logged_too(self):
        async def go():
            _, bob = pair(self.dir.name)
            bob.disabled_reason = "a proxy is in use"
            await bob.offer_received("alice", f"SEND a.txt {PUBLIC} 50000 10")
        run(go())
        self.assertIn("shown to user: DCC from alice ignored: a proxy is in use.", self.text())

    def test_chat_text_is_never_written(self):
        async def go():
            alice, bob = pair(self.dir.name)
            await alice.start_chat("bob")
            await until(lambda: bob.waiting_offers())
            await bob.accept(bob.waiting_offers()[0].id)
            await until(lambda: bob.chat_with("alice") and alice.chat_with("bob"))
            await alice.chat_send("bob", "my secret passphrase")
            await until(lambda: bob.host.lines)
            alice.shutdown()
            bob.shutdown()
        run(go())
        text = self.text()
        self.assertNotIn("my secret passphrase", text)
        self.assertIn("chat bob", text)

    def test_the_lines_use_the_dcc_logger(self):
        async def go():
            _, bob = pair(self.dir.name)
            with self.assertLogs("rudechat4.dcc", level="INFO") as caught:
                await bob.offer_received("alice", f"SEND a.txt {PUBLIC} 50000 10")
            return caught
        caught = run(go())
        self.assertTrue(all(r.name == "rudechat4.dcc" for r in caught.records))


class Settings(unittest.TestCase):
    def test_a_bad_setting_is_logged_by_the_dcc_logger(self):
        import configparser
        config = configparser.ConfigParser()
        config.read_dict({"DCC": {"dcc_max_file_mb": "lots"}})
        with self.assertLogs("rudechat4.dcc", level="WARNING"):
            dcc.DccSettings.from_config(config)


class Host(unittest.TestCase):
    def test_the_ctcp_sent_to_a_user_is_logged_with_the_server_name(self):
        from rudechat4.Client.rude_dcc_client import DccHost
        sent = []

        async def send_message(line):
            sent.append(line)

        client = type("C", (), {"server_name": "Example", "send_message": staticmethod(send_message)})()
        host = DccHost(client)
        self.assertEqual(host.label, "Example")
        with self.assertLogs("rudechat4.dcc", level="INFO") as caught:
            asyncio.run(host.send_ctcp("bob", "DCC SEND a.txt 1 2 3"))
        self.assertIn("DCC [Example] sent to bob via PRIVMSG: DCC SEND a.txt 1 2 3", caught.output[0])
        self.assertEqual(sent, ["PRIVMSG bob :\x01DCC SEND a.txt 1 2 3\x01"])


async def _fail(self, transfer):
    raise DccError("it broke")


async def _never(self, transfer):
    await asyncio.sleep(3600)


if __name__ == "__main__":
    unittest.main()
