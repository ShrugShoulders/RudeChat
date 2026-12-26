"""Check DCC transfers and chats between two managers over the loopback interface. No internet, no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import json
import os
import struct
import tempfile
import unittest

from rudechat4.Client import rude_dcc
from rudechat4.Client.rude_dcc import DccManager
from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccError, DccSettings

LOCAL = "127.0.0.1"


class FakeHost:
    """The owner of a manager. CTCP messages it sends are delivered to the manager on the other side."""
    def __init__(self, own_nick, address=LOCAL):
        self.own_nick = own_nick
        self.address = address
        self.said, self.lines, self.closed, self.opened, self.sent = [], [], [], [], []
        self.peer = None
        self.changes = 0

    async def send_ctcp(self, nick, text, notice=False):
        self.sent.append((text, notice))
        if self.peer is None:
            return
        if text.startswith("DCC REJECT"):
            self.peer.manager.peer_declined(self.own_nick, text)
        elif text.startswith("DCC "):
            await self.peer.manager.offer_received(self.own_nick, text[4:])

    def say(self, text):
        self.said.append(text)

    def changed(self):
        self.changes += 1

    def chat_line(self, nick, text, action):
        self.lines.append((nick, text, action))

    def chat_opened(self, nick):
        self.opened.append(nick)

    def chat_closed(self, nick):
        self.closed.append(nick)

    def local_address(self):
        return self.address


def pair(folder, send_address=LOCAL, receive_address=LOCAL, **settings):
    """Two managers, alice and bob, each with its own download folder."""
    values = dict(offer_timeout=5, max_transfers=5)
    values.update(settings)
    alice_host, bob_host = FakeHost("alice", send_address), FakeHost("bob", receive_address)
    alice = DccManager(alice_host, DccSettings(download_folder=os.path.join(folder, "alice"), **values),
                       allow_loopback=True, bind_host=LOCAL)
    bob = DccManager(bob_host, DccSettings(download_folder=os.path.join(folder, "bob"), **values),
                     allow_loopback=True, bind_host=LOCAL)
    alice_host.manager, bob_host.manager = alice, bob
    alice_host.peer, bob_host.peer = bob_host, alice_host
    return alice, bob


async def until(condition, seconds=5.0):
    end = asyncio.get_running_loop().time() + seconds
    while not condition():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("timed out waiting")
        await asyncio.sleep(0.01)


async def finish_sending(reader, writer):
    """End a fake sender the way a real one does: say there is no more, then wait for the receiver to hang up.

    Closing straight away, with acknowledgements still coming in, resets the connection on Linux. The
    receiver can then lose data it had not read yet.
    """
    try:
        writer.write_eof()
        await reader.read()
    except OSError:
        pass  # The receiver hung up first
    writer.close()


def run(test):
    return asyncio.run(asyncio.wait_for(test, 30))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def make_file(self, name="a.txt", size=300_000):
        path = os.path.join(self.dir.name, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = bytes(random_byte for random_byte in (i * 7 % 251 for i in range(size)))
        with open(path, "wb") as f:
            f.write(data)
        return path, data

    def read(self, *parts):
        with open(os.path.join(self.dir.name, *parts), "rb") as f:
            return f.read()


class SendAndReceive(Base):
    def test_an_active_send_arrives_whole(self):
        path, data = self.make_file()

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            self.assertEqual((offer.filename, offer.size, offer.nick), ("a.txt", len(data), "alice"))
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual((offer.state, sent.state), ("done", "done"))
            self.assertEqual(self.read("bob", "a.txt"), data)
            self.assertEqual(os.listdir(os.path.join(self.dir.name, "bob")), ["a.txt"])
            self.assertEqual(offer.position, len(data))
        run(go())

    def test_a_passive_send_arrives_whole(self):
        path, data = self.make_file()

        async def go():
            alice, bob = pair(self.dir.name, send_address=None)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            self.assertTrue(offer.token)
            self.assertEqual(offer.port, 0)
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual((offer.state, sent.state), ("done", "done"))
            self.assertEqual(self.read("bob", "a.txt"), data)
        run(go())

    def test_a_file_with_spaces_in_its_name(self):
        path, data = self.make_file("my holiday photo.jpg", 5000)

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            self.assertEqual(offer.filename, "my holiday photo.jpg")
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual(self.read("bob", "my holiday photo.jpg"), data)
        run(go())

    def test_an_existing_file_is_never_overwritten(self):
        path, data = self.make_file(size=2000)
        os.makedirs(os.path.join(self.dir.name, "bob"))
        with open(os.path.join(self.dir.name, "bob", "a.txt"), "wb") as f:
            f.write(b"mine")

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual(self.read("bob", "a.txt"), b"mine")
            self.assertEqual(self.read("bob", "a (1).txt"), data)
        run(go())

    def test_a_hostile_file_name_stays_in_the_download_folder(self):
        _, data = self.make_file(size=3000)

        async def go():
            bob_host = FakeHost("bob")
            bob = DccManager(bob_host, DccSettings(download_folder=os.path.join(self.dir.name, "bob")),
                             allow_loopback=True, bind_host=LOCAL)
            sent = []

            async def serve(reader, writer):
                writer.write(data)
                await writer.drain()
                await reader.read()
                writer.close()
                sent.append(True)

            server = await asyncio.start_server(serve, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            await bob.offer_received("mallory", f"SEND ../../evil.txt {dcc.ip_to_int(LOCAL)} {port} {len(data)}")
            offer = bob.waiting_offers()[0]
            self.assertEqual(offer.filename, "evil.txt")
            await bob.accept(offer.id)
            await until(lambda: not offer.live)
            server.close()
            self.assertEqual(self.read("bob", "evil.txt"), data)
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "evil.txt")))
        run(go())

    def test_the_receiver_sends_acknowledgements(self):
        _, data = self.make_file(size=200_000)

        async def go():
            bob = DccManager(FakeHost("bob"), DccSettings(download_folder=os.path.join(self.dir.name, "bob")),
                             allow_loopback=True, bind_host=LOCAL)
            acks = []

            async def serve(reader, writer):
                writer.write(data)
                await writer.drain()
                while not acks or acks[-1] != len(data):
                    chunk = await reader.readexactly(4)
                    acks.append(struct.unpack("!I", chunk)[0])
                writer.close()

            server = await asyncio.start_server(serve, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            await bob.offer_received("alice", f"SEND f.bin {dcc.ip_to_int(LOCAL)} {port} {len(data)}")
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live)
            server.close()
            self.assertEqual(offer.state, "done")
            # The fake sender reads the acknowledgements in its own task, which may not have run yet when the
            # download ends, so wait for the last one instead of reading the list at once.
            await until(lambda: acks and acks[-1] == len(data))
            self.assertEqual(acks[-1], len(data))
            self.assertEqual(acks, sorted(acks))
        run(go())

    def test_an_offer_with_no_size_is_read_to_the_end(self):
        data = b"hello world" * 100

        async def go():
            bob = DccManager(FakeHost("bob"), DccSettings(download_folder=os.path.join(self.dir.name, "bob")),
                             allow_loopback=True, bind_host=LOCAL)

            async def serve(reader, writer):
                writer.write(data)
                await writer.drain()
                await finish_sending(reader, writer)

            server = await asyncio.start_server(serve, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            await bob.offer_received("alice", f"SEND f.txt {dcc.ip_to_int(LOCAL)} {port}")
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live)
            server.close()
            self.assertEqual(offer.state, "done")
            self.assertEqual(self.read("bob", "f.txt"), data)
        run(go())

    def test_a_download_with_no_size_still_stops_at_the_limit(self):
        async def go():
            bob = DccManager(FakeHost("bob"), DccSettings(download_folder=os.path.join(self.dir.name, "bob"), max_file_mb=1),
                             allow_loopback=True, bind_host=LOCAL)

            async def serve(reader, writer):
                try:
                    for _ in range(40):
                        writer.write(b"x" * 65536)
                        await writer.drain()
                except ConnectionError:
                    pass
                await finish_sending(reader, writer)

            server = await asyncio.start_server(serve, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            await bob.offer_received("alice", f"SEND f.txt {dcc.ip_to_int(LOCAL)} {port}")
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live)
            server.close()
            self.assertEqual(offer.state, "failed")
            self.assertIn("limit", offer.note)
        run(go())

    def test_a_connection_that_closes_early_fails_and_keeps_the_part(self):
        async def go():
            bob = DccManager(FakeHost("bob"), DccSettings(download_folder=os.path.join(self.dir.name, "bob")),
                             allow_loopback=True, bind_host=LOCAL)

            async def serve(reader, writer):
                writer.write(b"x" * 1000)
                await writer.drain()
                await finish_sending(reader, writer)

            server = await asyncio.start_server(serve, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            await bob.offer_received("alice", f"SEND f.txt {dcc.ip_to_int(LOCAL)} {port} 5000")
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live)
            server.close()
            self.assertEqual(offer.state, "failed")
            self.assertTrue(os.path.exists(os.path.join(self.dir.name, "bob", "f.txt.part")))
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "bob", "f.txt")))
        run(go())

    def test_a_refused_connection_fails_cleanly(self):
        async def go():
            bob = DccManager(FakeHost("bob"), DccSettings(download_folder=os.path.join(self.dir.name, "bob")),
                             allow_loopback=True, bind_host=LOCAL)
            server = await asyncio.start_server(lambda r, w: None, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            server.close()
            await server.wait_closed()
            await bob.offer_received("alice", f"SEND f.txt {dcc.ip_to_int(LOCAL)} {port} 10")
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live)
            self.assertEqual(offer.state, "failed")
            self.assertIn("refused", offer.note)
            self.assertIn("127.0.0.1", offer.note)
        run(go())

    def test_the_sender_waits_for_the_final_acknowledgement(self):
        path, data = self.make_file(size=100_000)

        async def go():
            alice, _ = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: sent.port)
            reader, writer = await asyncio.open_connection(LOCAL, sent.port)
            got = await reader.readexactly(len(data))
            self.assertEqual(got, data)
            await asyncio.sleep(0.2)
            self.assertTrue(sent.live)  # Still waiting to hear we have it all
            writer.write(struct.pack("!I", len(data)))
            await writer.drain()
            await until(lambda: not sent.live)
            self.assertEqual(sent.state, "done")
            writer.close()
        run(go())

    def test_a_sender_that_never_hears_back_still_finishes(self):
        path, data = self.make_file(size=10_000)
        old = rude_dcc.FINAL_ACK_TIMEOUT
        rude_dcc.FINAL_ACK_TIMEOUT = 0.3
        self.addCleanup(setattr, rude_dcc, "FINAL_ACK_TIMEOUT", old)

        async def go():
            alice, _ = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: sent.port)
            reader, writer = await asyncio.open_connection(LOCAL, sent.port)
            await reader.readexactly(len(data))
            await until(lambda: not sent.live)
            self.assertEqual(sent.state, "done")
            self.assertIn("never confirmed", sent.note)
            writer.close()
        run(go())


class Resume(Base):
    def partial(self, data, have, nick="alice"):
        folder = os.path.join(self.dir.name, "bob")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "a.txt.part"), "wb") as f:
            f.write(data[:have])
        with open(os.path.join(folder, "a.txt.part.json"), "w") as f:
            json.dump({"nick": nick, "size": len(data)}, f)

    def test_a_partial_download_is_continued(self):
        path, data = self.make_file(size=400_000)
        self.partial(data, 150_000)

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual((offer.state, sent.state), ("done", "done"))
            self.assertEqual(sent.start_at, 150_000)
            self.assertEqual(offer.start_at, 150_000)
            self.assertEqual(self.read("bob", "a.txt"), data)
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "bob", "a.txt.part.json")))
        run(go())

    def test_a_partial_file_from_someone_else_is_not_continued(self):
        path, data = self.make_file(size=100_000)
        self.partial(data, 50_000, nick="mallory")

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual(sent.start_at, 0)
            self.assertEqual(self.read("bob", "a.txt"), data)
        run(go())

    def test_resume_can_be_turned_off(self):
        path, data = self.make_file(size=100_000)
        self.partial(data, 50_000)

        async def go():
            alice, bob = pair(self.dir.name, auto_resume=False)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual(sent.start_at, 0)
            self.assertEqual(self.read("bob", "a.txt"), data)
        run(go())

    def test_a_sender_that_ignores_resume_gets_a_download_from_the_start(self):
        path, data = self.make_file(size=100_000)
        self.partial(data, 50_000)
        old = rude_dcc.RESUME_WAIT
        rude_dcc.RESUME_WAIT = 0.3
        self.addCleanup(setattr, rude_dcc, "RESUME_WAIT", old)

        async def go():
            alice, bob = pair(self.dir.name)

            async def ignore(nick, offer):
                raise DccError("not supported")

            alice._resume_received = ignore
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: not offer.live and not sent.live)
            self.assertEqual(offer.start_at, 0)
            self.assertEqual(self.read("bob", "a.txt"), data)
        run(go())

    def test_a_resume_past_the_end_is_refused(self):
        path, data = self.make_file(size=1000)

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: sent.port)
            await alice.offer_received("bob", f"RESUME a.txt {sent.port} 5000")
            self.assertEqual(sent.start_at, 0)
            self.assertTrue(any("past the end" in text for text in alice.host.said))
            alice.shutdown()
        run(go())


class Offers(Base):
    def manager(self, **settings):
        host = FakeHost("bob")
        values = dict(download_folder=os.path.join(self.dir.name, "bob"))
        values.update(settings)
        return DccManager(host, DccSettings(**values)), host

    def test_an_offer_on_a_private_address_is_refused_by_default(self):
        async def go():
            bob, host = self.manager()
            await bob.offer_received("mallory", "SEND a.txt 3232235777 50000 10")
            self.assertEqual(bob.list(), [])
            self.assertTrue(any("private" in text for text in host.said))
        run(go())

    def test_an_offer_on_this_machine_is_refused_even_when_private_is_allowed(self):
        async def go():
            bob, host = self.manager(allow_private=True)
            await bob.offer_received("mallory", f"SEND a.txt {dcc.ip_to_int('127.0.0.1')} 50000 10")
            await bob.offer_received("mallory", f"CHAT chat {dcc.ip_to_int('127.0.0.1')} 50000")
            self.assertEqual(bob.list(), [])
        run(go())

    def test_a_private_address_is_accepted_when_allowed(self):
        async def go():
            bob, host = self.manager(allow_private=True)
            await bob.offer_received("alice", "SEND a.txt 3232235777 50000 10")
            self.assertEqual(len(bob.list()), 1)
        run(go())

    def test_a_low_port_is_refused(self):
        async def go():
            bob, host = self.manager()
            await bob.offer_received("mallory", f"SEND a.txt {dcc.ip_to_int('8.8.8.8')} 22 10")
            self.assertEqual(bob.list(), [])
        run(go())

    def test_a_file_over_the_limit_is_refused(self):
        async def go():
            bob, host = self.manager(max_file_mb=1)
            await bob.offer_received("alice", f"SEND big.iso {dcc.ip_to_int('8.8.8.8')} 50000 {2 * 1024 * 1024}")
            self.assertEqual(bob.list(), [])
            self.assertTrue(any("limit" in text for text in host.said))
        run(go())

    def test_nothing_is_started_by_an_offer_alone(self):
        async def go():
            bob, host = self.manager()
            await bob.offer_received("alice", f"SEND a.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
            self.assertEqual([t.state for t in bob.list()], ["offered"])
            self.assertFalse(os.path.exists(os.path.join(self.dir.name, "bob")))
        run(go())

    def test_a_proxy_or_the_setting_turns_dcc_off(self):
        async def go():
            for reason, settings in (("a proxy is in use", {}), ("", {"enabled": False})):
                bob, host = self.manager(**settings)
                bob.disabled_reason = reason
                await bob.offer_received("alice", f"SEND a.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
                self.assertEqual(bob.list(), [])
                self.assertEqual(len(host.said), 1)
                with self.assertRaises(DccError):
                    await bob.send_file("alice", __file__)
                with self.assertRaises(DccError):
                    await bob.start_chat("alice")
        run(go())

    def test_secure_dcc_is_refused_with_a_reason(self):
        async def go():
            bob, host = self.manager()
            await bob.offer_received("alice", f"SSEND a.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
            self.assertEqual(bob.list(), [])
            self.assertTrue(any("not supported" in text for text in host.said))
        run(go())

    def test_a_nonsense_offer_is_ignored(self):
        async def go():
            bob, host = self.manager()
            for text in ("SEND", "FOO bar", "SEND a b c", "x" * 600):
                await bob.offer_received("alice", text)
            self.assertEqual(bob.list(), [])
        run(go())

    def test_one_user_can_only_have_a_few_offers_waiting(self):
        async def go():
            bob, host = self.manager(offer_limits=True)
            for number in range(5):
                await bob.offer_received("alice", f"SEND f{number}.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
            self.assertEqual(len(bob.waiting_offers("alice")), rude_dcc.MAX_OFFERS_PER_NICK)
        run(go())

    def test_offers_from_one_user_are_rate_limited(self):
        async def go():
            bob, host = self.manager(offer_limits=True)
            for number in range(20):
                await bob.offer_received("alice", "nonsense")
            self.assertEqual(len(host.said), rude_dcc.OFFER_RATE[0])
        run(go())

    def test_there_is_no_file_size_limit_unless_one_is_set(self):
        async def go():
            bob, host = self.manager()
            await bob.offer_received("alice", f"SEND huge.iso {dcc.ip_to_int('8.8.8.8')} 50000 {50 * 1024 ** 3}")
            self.assertEqual(len(bob.waiting_offers()), 1)
            limited, host = self.manager(max_file_mb=10)
            await limited.offer_received("alice", f"SEND huge.iso {dcc.ip_to_int('8.8.8.8')} 50000 {50 * 1024 ** 3}")
            self.assertEqual(limited.list(), [])
            self.assertTrue(any("limit" in text for text in host.said))
            bob.shutdown()
        run(go())

    def test_there_are_no_offer_limits_unless_asked_for(self):
        async def go():
            bob, host = self.manager()
            for number in range(40):
                await bob.offer_received("alice", f"SEND f{number}.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
            self.assertEqual(len(bob.waiting_offers("alice")), 40)
            bob.shutdown()
        run(go())

    def test_an_offer_nobody_answers_expires(self):
        async def go():
            bob, host = self.manager(offer_timeout=0.1)
            await bob.offer_received("alice", f"SEND a.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
            offer = bob.list()[0]
            await until(lambda: offer.state == "expired")
            with self.assertRaises(DccError):
                await bob.accept(offer.id)
        run(go())

    def test_rejecting_tells_the_sender(self):
        path, _ = self.make_file(size=1000)

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: bob.waiting_offers())
            bob.reject(bob.waiting_offers()[0].id)
            await until(lambda: not sent.live)
            self.assertEqual(sent.state, "rejected")
            self.assertTrue(any(text.startswith("DCC REJECT") and notice for text, notice in bob.host.sent))
        run(go())

    def test_accepting_twice_or_a_wrong_number_raises(self):
        async def go():
            bob, host = self.manager()
            with self.assertRaises(DccError):
                await bob.accept(99)
            with self.assertRaises(DccError):
                bob.reject(99)
            with self.assertRaises(DccError):
                bob.cancel(99)
        run(go())

    def test_too_many_transfers_at_once_are_refused(self):
        path, _ = self.make_file(size=1000)

        async def go():
            alice, bob = pair(self.dir.name, max_transfers=1)
            await alice.send_file("bob", path)
            with self.assertRaises(DccError):
                await alice.send_file("bob", path)
            alice.shutdown()
        run(go())

    def test_sending_something_that_is_not_a_file_is_refused(self):
        async def go():
            bob, host = self.manager()
            with self.assertRaises(DccError):
                await bob.send_file("alice", self.dir.name)
            with self.assertRaises(DccError):
                await bob.send_file("alice", os.path.join(self.dir.name, "missing"))
            empty = os.path.join(self.dir.name, "empty")
            open(empty, "w").close()
            with self.assertRaisesRegex(DccError, "empty"):
                await bob.send_file("alice", empty)
        run(go())

    def test_a_wrong_token_does_not_start_a_passive_send(self):
        path, _ = self.make_file(size=1000)

        async def go():
            alice, bob = pair(self.dir.name, send_address=None)
            sent = await alice.send_file("bob", path)
            await until(lambda: sent.token)
            await alice.offer_received("bob", f"SEND a.txt {dcc.ip_to_int(LOCAL)} 50000 1000 wrongtoken")
            self.assertIsNone(sent.peer)
            await alice.offer_received("mallory", f"SEND a.txt {dcc.ip_to_int(LOCAL)} 50000 1000 {sent.token}")
            self.assertIsNone(sent.peer)
            alice.shutdown()
        run(go())

    def test_cancelling_a_waiting_send_closes_its_port(self):
        path, _ = self.make_file(size=1000)

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            await until(lambda: sent.port)
            alice.cancel(sent.id)
            await asyncio.sleep(0.05)
            self.assertEqual(sent.state, "cancelled")
            with self.assertRaises(OSError):
                await asyncio.open_connection(LOCAL, sent.port)
        run(go())

    def test_cancelling_a_running_download_keeps_the_part(self):
        async def go():
            bob, host = self.manager()
            bob.allow_loopback, bob.bind_host = True, LOCAL

            async def serve(reader, writer):
                writer.write(b"x" * 1000)
                await writer.drain()
                await asyncio.sleep(10)

            server = await asyncio.start_server(serve, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            await bob.offer_received("alice", f"SEND f.txt {dcc.ip_to_int(LOCAL)} {port} 5000")
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: offer.position == 1000)
            bob.cancel(offer.id)
            await asyncio.sleep(0.05)
            server.close()
            self.assertEqual(offer.state, "cancelled")
            self.assertTrue(os.path.exists(os.path.join(self.dir.name, "bob", "f.txt.part")))
        run(go())

    def test_clearing_keeps_live_transfers(self):
        async def go():
            bob, host = self.manager()
            await bob.offer_received("alice", f"SEND a.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
            await bob.offer_received("alice", f"SEND b.txt {dcc.ip_to_int('8.8.8.8')} 50000 10")
            bob.reject(bob.list()[0].id)
            bob.clear_finished()
            self.assertEqual([t.filename for t in bob.list()], ["b.txt"])
        run(go())

    make_file = Base.make_file


class Chat(Base):
    def test_an_active_chat_carries_lines_both_ways(self):
        async def go():
            alice, bob = pair(self.dir.name)
            started = await alice.start_chat("bob")
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            self.assertEqual(offer.kind, "chat")
            await bob.accept(offer.id)
            await until(lambda: started.state == "active" and offer.state == "active")
            self.assertTrue(await alice.chat_send("bob", "hello bob"))
            self.assertTrue(await bob.chat_send("alice", "hi alice"))
            await bob.chat_send("alice", "waves", action=True)
            await until(lambda: len(alice.host.lines) == 2 and len(bob.host.lines) == 1)
            self.assertEqual(bob.host.lines, [("alice", "hello bob", False)])
            self.assertEqual((alice.host.opened, bob.host.opened), (["bob"], ["alice"]))
            self.assertEqual(alice.host.lines, [("bob", "hi alice", False), ("bob", "waves", True)])
        run(go())

    def test_a_passive_chat_works(self):
        async def go():
            alice, bob = pair(self.dir.name, send_address=None)
            started = await alice.start_chat("bob")
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: started.state == "active" and offer.state == "active")
            await alice.chat_send("bob", "through")
            await until(lambda: bob.host.lines)
            self.assertEqual(bob.host.lines[0][1], "through")
        run(go())

    def test_closing_a_chat_tells_the_other_side(self):
        async def go():
            alice, bob = pair(self.dir.name)
            started = await alice.start_chat("bob")
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: started.state == "active" and offer.state == "active")
            alice.cancel(started.id)
            await until(lambda: offer.state == "done")
            self.assertEqual(bob.host.closed, ["alice"])
            self.assertFalse(await bob.chat_send("alice", "anyone?"))
        run(go())

    def test_sending_without_a_chat_returns_false(self):
        async def go():
            alice, _ = pair(self.dir.name)
            self.assertFalse(await alice.chat_send("bob", "hi"))
        run(go())

    def test_a_second_chat_with_the_same_user_is_refused(self):
        async def go():
            alice, bob = pair(self.dir.name)
            await alice.start_chat("bob")
            with self.assertRaises(DccError):
                await alice.start_chat("bob")
            alice.shutdown()
        run(go())

    def test_a_long_line_is_sent_in_pieces_and_newlines_are_removed(self):
        async def go():
            alice, bob = pair(self.dir.name)
            started = await alice.start_chat("bob")
            await until(lambda: bob.waiting_offers())
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: started.state == "active" and offer.state == "active")
            await alice.chat_send("bob", "a" * 1000 + "\nQUIT")
            await until(lambda: len("".join(text for _, text, _ in bob.host.lines)) >= 1004)
            lines = [text for _, text, _ in bob.host.lines]
            self.assertTrue(all(len(line.encode()) <= rude_dcc.MAX_CHAT_LINE for line in lines))
            self.assertEqual("".join(lines), "a" * 1000 + " QUIT")
        run(go())

    def test_control_characters_in_an_incoming_line_are_dropped(self):
        async def go():
            bob, _ = pair(self.dir.name)[1], None

            async def serve(reader, writer):
                writer.write(b"hi\x01there\r\n\r\n   \r\nnext\n")
                await writer.drain()
                await asyncio.sleep(0.3)
                writer.close()

            server = await asyncio.start_server(serve, LOCAL, 0)
            port = server.sockets[0].getsockname()[1]
            await bob.offer_received("alice", f"CHAT chat {dcc.ip_to_int(LOCAL)} {port}")
            offer = bob.waiting_offers()[0]
            await bob.accept(offer.id)
            await until(lambda: len(bob.host.lines) == 2)
            server.close()
            self.assertEqual([text for _, text, _ in bob.host.lines], ["hithere", "next"])
        run(go())

    def test_a_passive_chat_answer_with_the_wrong_token_is_ignored(self):
        async def go():
            alice, bob = pair(self.dir.name, send_address=None)
            started = await alice.start_chat("bob")
            await until(lambda: started.token)
            await alice.offer_received("bob", f"CHAT chat {dcc.ip_to_int(LOCAL)} 50000 wrong")
            self.assertIsNone(started.peer)
            alice.shutdown()
        run(go())


class Shutdown(Base):
    def test_downloads_still_start_after_a_disconnect(self):
        path, data = self.make_file()

        async def test():
            alice, bob = pair(self.dir.name)
            bob.shutdown()  # What /disconnect does. /connect keeps the same manager.
            bob.trust("alice")
            await alice.send_file("bob", path)
            await until(lambda: [t.state for t in bob.list()] == ["done"])
            alice.shutdown()
            bob.shutdown()

        run(test())

    def test_shutdown_stops_everything(self):
        path, _ = self.make_file(size=1000)

        async def go():
            alice, bob = pair(self.dir.name)
            sent = await alice.send_file("bob", path)
            chat = await alice.start_chat("carol")
            await until(lambda: sent.port and chat.port)
            alice.shutdown()
            await asyncio.sleep(0.05)
            self.assertEqual({sent.state, chat.state}, {"cancelled"})
            with self.assertRaises(OSError):
                await asyncio.open_connection(LOCAL, sent.port)
        run(go())

    make_file = Base.make_file


if __name__ == "__main__":
    unittest.main()
