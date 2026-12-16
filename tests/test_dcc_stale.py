"""A warning when an offer waited so long that the sender has probably closed its port."""
import asyncio
import unittest
from unittest import mock

from rudechat4.Client import rude_dcc
from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccError
from test_dcc_transfer import Base, pair, until, run

PUBLIC = "3232235777"


async def _never(self, transfer):
    await asyncio.sleep(3600)


async def _refused(self, transfer):
    raise DccError("Could not connect to them.")


class Stale(Base):
    def offer(self, bob, name="a.epub"):
        return bob.offer_received("alice", f"SEND {name} {PUBLIC} 50000 1000")

    def told(self, bob):
        return [text for text in bob.host.said if "waited" in text]

    def test_an_offer_that_waited_is_warned_about_when_accepted(self):
        async def go():
            _, bob = pair(self.dir.name)
            await self.offer(bob)
            await asyncio.sleep(0.12)
            with mock.patch.object(rude_dcc, "STALE_OFFER", 0.05), mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
                with self.assertLogs("rudechat4.dcc", level="WARNING") as caught:
                    await bob.accept(bob.waiting_offers()[0].id)
                bob.shutdown()
            self.assertEqual(len(self.told(bob)), 1)
            self.assertIn("a.epub", self.told(bob)[0])
            self.assertIn("ask them to send it again", self.told(bob)[0])
            self.assertIn("sender may have closed its port", caught.output[0])
        run(go())

    def test_a_fresh_offer_gets_no_warning(self):
        async def go():
            _, bob = pair(self.dir.name)
            await self.offer(bob)
            with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
                await bob.accept(bob.waiting_offers()[0].id)
                bob.shutdown()
            self.assertEqual(self.told(bob), [])
            self.assertEqual(bob.list()[0].waited, 0)
        run(go())

    def test_a_download_that_waited_in_the_queue_is_warned_about_when_it_starts(self):
        async def go():
            _, bob = pair(self.dir.name, max_transfers=1)
            await self.offer(bob, "one.epub")
            await self.offer(bob, "two.epub")
            with mock.patch.object(rude_dcc, "STALE_OFFER", 0.05), mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
                bob.accept_all()
                first, second = bob.list()
                self.assertEqual(second.state, "queued")
                self.assertEqual(self.told(bob), [])   # The first started at once
                await asyncio.sleep(0.12)
                bob.cancel(first.id)                   # Frees the slot, so the second starts
                await until(lambda: second.state == "connecting")
                bob.shutdown()
            self.assertEqual(len(self.told(bob)), 1)
            self.assertIn("two.epub", self.told(bob)[0])
        run(go())

    def test_a_failure_after_a_long_wait_says_the_sender_may_have_closed_the_port(self):
        async def go():
            _, bob = pair(self.dir.name)
            await self.offer(bob)
            await asyncio.sleep(0.12)
            with mock.patch.object(rude_dcc, "STALE_OFFER", 0.05), mock.patch.object(rude_dcc.DccManager, "_receive", new=_refused):
                await bob.accept(bob.waiting_offers()[0].id)
                await until(lambda: not bob.list()[0].live)
            transfer = bob.list()[0]
            self.assertEqual(transfer.state, "failed")
            self.assertIn("Could not connect to them.", transfer.note)
            self.assertIn("may have closed its port", transfer.note)
            self.assertTrue(any("may have closed its port" in text for text in bob.host.said))
        run(go())

    def test_a_failure_after_a_short_wait_has_no_such_hint(self):
        async def go():
            _, bob = pair(self.dir.name)
            await self.offer(bob)
            with mock.patch.object(rude_dcc.DccManager, "_receive", new=_refused):
                await bob.accept(bob.waiting_offers()[0].id)
                await until(lambda: not bob.list()[0].live)
            self.assertEqual(bob.list()[0].note, "Could not connect to them.")
        run(go())

    def test_a_file_you_send_is_never_warned_about(self):
        path, _ = self.make_file("out.bin", 500)

        async def go():
            alice, bob = pair(self.dir.name)
            with mock.patch.object(rude_dcc, "STALE_OFFER", 0):
                sent = await alice.send_file("bob", path)
                await until(lambda: bob.waiting_offers())
                await asyncio.sleep(0.02)
                await bob.accept(bob.waiting_offers()[0].id)
                await until(lambda: not sent.live)
            self.assertEqual(self.told(alice), [])
        run(go())

    def test_the_wait_is_put_in_words(self):
        self.assertEqual(dcc.format_wait(45.9), "45 seconds")
        self.assertEqual(dcc.format_wait(120), "2 minutes")
        self.assertEqual(dcc.format_wait(100), "2 minutes")


if __name__ == "__main__":
    unittest.main()
