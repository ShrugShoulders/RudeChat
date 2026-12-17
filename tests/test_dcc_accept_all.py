"""Accept All and auto-accept for DCC downloads: the manager, the /dcc commands and the window."""
import asyncio
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from rudechat4.Client import rude_dcc
from rudechat4.Util.dcc import DccError
from test_dcc_transfer import Base, pair, until, run, FakeHost
from test_dcc_client import make_client, privmsg, PUBLIC, RudeChatClient

try:
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from rudechat4.GUI.dcc_window import DccWindow
    from test_dcc_window import Host
    from rudechat4.Client.rude_dcc import DccManager
    from rudechat4.Util.dcc import DccSettings
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


class Manager(Base):
    def files(self, count, size=3000):
        return [self.make_file(f"book{n}.epub", size + n) for n in range(count)]

    def test_accept_all_takes_every_waiting_file_and_the_extra_ones_queue(self):
        books = self.files(3)

        async def go():
            alice, bob = pair(self.dir.name, max_transfers=1)
            alice.settings.max_transfers = 10
            sent = [await alice.send_file("bob", path) for path, _ in books]
            await until(lambda: len(bob.waiting_offers()) == 3)
            taken = bob.accept_all()
            self.assertEqual(len(taken), 3)
            states = sorted(t.state for t in taken)
            self.assertEqual(states.count("queued"), 2)   # Only one may run at once
            self.assertLessEqual(bob.active_count(), 1)
            await until(lambda: all(not t.live for t in taken) and all(not s.live for s in sent))
            self.assertEqual([t.state for t in taken], ["done"] * 3)
            for n, (path, data) in enumerate(books):
                self.assertEqual(self.read("bob", f"book{n}.epub"), data)
        run(go())

    def test_accept_all_can_be_limited_to_one_nick(self):
        async def go():
            _, bob = pair(self.dir.name)
            for nick in ("alice", "carol"):
                await bob.offer_received(nick, f"SEND {nick}.txt {PUBLIC} 50000 10")
            self.assertEqual(len(bob.waiting_offers()), 2)
            taken = bob.accept_all("carol")
            self.assertEqual([t.nick for t in taken], ["carol"])
            self.assertEqual([t.nick for t in bob.waiting_offers()], ["alice"])
            bob.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())

    def test_a_chat_invitation_is_not_accepted_by_accept_all(self):
        async def go():
            _, bob = pair(self.dir.name)
            await bob.offer_received("alice", f"CHAT chat {PUBLIC} 50000")
            await bob.offer_received("alice", f"SEND a.txt {PUBLIC} 50000 10")
            taken = bob.accept_all()
            self.assertEqual([t.kind for t in taken], ["receive"])
            self.assertEqual([t.kind for t in bob.waiting_offers()], ["chat"])
            bob.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())

    def test_a_queued_download_does_not_expire_while_it_waits(self):
        async def go():
            _, bob = pair(self.dir.name, max_transfers=1, offer_timeout=10)
            for n in range(2):
                await bob.offer_received("alice", f"SEND f{n}.txt {PUBLIC} 50000 10")
            bob.accept_all()
            queued = bob.queued()
            self.assertEqual(len(queued), 1)
            self.assertIsNone(queued[0].timer)
            bob.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())

    def test_a_queued_download_can_be_cancelled_and_never_starts(self):
        async def go():
            _, bob = pair(self.dir.name, max_transfers=1)
            for n in range(2):
                await bob.offer_received("alice", f"SEND f{n}.txt {PUBLIC} 50000 10")
            bob.accept_all()
            second = bob.queued()[0]
            bob.cancel(second.id)
            self.assertEqual(second.state, "cancelled")
            bob._start_queued()
            self.assertEqual(second.state, "cancelled")
            bob.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())

    def test_nothing_waiting_gives_an_empty_list_and_a_disabled_dcc_refuses(self):
        async def go():
            _, bob = pair(self.dir.name)
            self.assertEqual(bob.accept_all(), [])
            bob.disabled_reason = "a proxy is in use"
            with self.assertRaises(DccError):
                bob.accept_all()
        run(go())

    def test_with_no_limit_set_every_download_starts_at_once(self):
        async def go():
            _, bob = pair(self.dir.name, max_transfers=0)
            for n in range(40):
                await bob.offer_received("alice", f"SEND f{n}.txt {PUBLIC} 50000 10")
            taken = bob.accept_all()
            self.assertEqual(len(taken), 40)
            self.assertEqual({t.state for t in taken}, {"connecting"})
            self.assertEqual(bob.queued(), [])
            bob.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())

    def test_a_limit_can_still_be_set_and_the_queue_has_no_length_limit(self):
        async def go():
            _, bob = pair(self.dir.name, max_transfers=2)
            for n in range(250):
                await bob.offer_received("alice", f"SEND f{n}.txt {PUBLIC} 50000 10")
            taken = bob.accept_all()
            self.assertEqual(len(taken), 250)
            self.assertEqual(len(bob.queued()), 248)
            bob.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())

    def test_shutdown_does_not_start_queued_downloads(self):
        async def go():
            _, bob = pair(self.dir.name, max_transfers=1)
            for n in range(3):
                await bob.offer_received("alice", f"SEND f{n}.txt {PUBLIC} 50000 10")
            taken = bob.accept_all()
            bob.shutdown()
            await asyncio.sleep(0.05)
            self.assertTrue(all(t.state == "cancelled" for t in taken))
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())


class Auto(Base):
    def test_a_trusted_nick_sends_many_files_with_no_clicks_past_the_usual_limits(self):
        books = [self.make_file(f"b{n}.epub", 2000 + n) for n in range(8)]   # More than 3 waiting or 6 a minute

        async def go():
            alice, bob = pair(self.dir.name, max_transfers=2)
            alice.settings.max_transfers = 20
            bob.trust("alice")
            sent = [await alice.send_file("bob", path) for path, _ in books]
            await until(lambda: all(not s.live for s in sent) and len(bob.list()) == 8 and not any(t.live for t in bob.list()))
            self.assertEqual([t.state for t in bob.list()], ["done"] * 8)
            for n, (path, data) in enumerate(books):
                self.assertEqual(self.read("bob", f"b{n}.epub"), data)
            self.assertTrue(any("automatically" in text for text in bob.host.said))
        run(go())

    def test_an_untrusted_nick_still_has_to_be_answered_and_is_limited(self):
        async def go():
            alice, bob = pair(self.dir.name, offer_limits=True)
            for n in range(5):
                await bob.offer_received("alice", f"SEND f{n}.txt {PUBLIC} 50000 10")
            self.assertEqual(len(bob.waiting_offers()), 3)   # Three per user
            self.assertTrue(all(t.state == "offered" for t in bob.list()))
        run(go())

    def test_trusting_takes_the_offers_already_waiting_and_untrusting_stops_it(self):
        async def go():
            _, bob = pair(self.dir.name, max_transfers=1)
            await bob.offer_received("Alice", f"SEND a.txt {PUBLIC} 50000 10")
            taken = bob.trust("alice")
            self.assertEqual(len(taken), 1)
            self.assertTrue(bob.is_trusted("ALICE"))
            self.assertTrue(bob.untrust("alice"))
            self.assertFalse(bob.untrust("alice"))
            await bob.offer_received("alice", f"SEND b.txt {PUBLIC} 50000 10")
            self.assertEqual([t.state for t in bob.waiting_offers()], ["offered"])
            bob.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            run(go())

    def test_a_trusted_nick_does_not_skip_the_size_limit_or_address_checks(self):
        async def go():
            _, bob = pair(self.dir.name, max_file_mb=1)
            bob.trust("alice")
            bob.allow_loopback = False
            await bob.offer_received("alice", f"SEND big.bin {PUBLIC} 50000 {5 * 1024 * 1024}")
            await bob.offer_received("alice", "SEND local.bin 2130706433 50000 10")   # 127.0.0.1
            self.assertEqual(bob.list(), [])
            self.assertTrue(any("refused" in text for text in bob.host.said))
        run(go())

    def test_a_trusted_nick_cannot_auto_accept_a_chat(self):
        async def go():
            _, bob = pair(self.dir.name)
            bob.trust("alice")
            await bob.offer_received("alice", f"CHAT chat {PUBLIC} 50000")
            self.assertEqual([(t.kind, t.state) for t in bob.list()], [("chat", "offered")])
            bob.shutdown()
        run(go())

    def test_trust_does_not_apply_while_dcc_is_off(self):
        async def go():
            _, bob = pair(self.dir.name)
            bob.trust("alice")
            bob.disabled_reason = "a proxy is in use"
            await bob.offer_received("alice", f"SEND a.txt {PUBLIC} 50000 10")
            self.assertEqual(bob.list(), [])
        run(go())


async def _never(self, transfer):
    await asyncio.sleep(3600)


@unittest.skipIf(RudeChatClient is None, "RudeChatClient could not be imported")
class Commands(unittest.TestCase):
    def offer(self, client, nick="bob", name="a.epub"):
        privmsg(client, f"\x01DCC SEND {name} {PUBLIC} 50000 1000\x01", source=f"{nick}!u@h")

    def run_cmd(self, client, line):
        async def go():
            await client.cmd_dcc(line.split())
            await asyncio.sleep(0)
            client.states = [t.state for t in client.dcc.list()]   # Before the shutdown cancels them
            client.dcc.shutdown()
        with mock.patch.object(rude_dcc.DccManager, "_receive", new=_never):
            asyncio.run(go())

    def test_accept_all_accepts_every_waiting_file(self):
        client = make_client()
        self.offer(client, name="a.epub")
        self.offer(client, name="b.epub")
        self.run_cmd(client, "/dcc accept all")
        self.assertTrue(any("Accepted 2 files" in text for text in client.shown), client.shown)

    def test_accept_all_from_a_nick_and_the_empty_case(self):
        client = make_client()
        self.run_cmd(client, "/dcc accept all")
        self.assertTrue(any("no file offers waiting" in text for text in client.shown))
        client.shown.clear()
        self.offer(client, nick="bob")
        self.run_cmd(client, "/dcc accept all carol")
        self.assertTrue(any("from carol" in text for text in client.shown))
        self.assertEqual(client.states, ["offered"])

    def test_auto_adds_lists_and_removes_a_nick(self):
        client = make_client()
        self.offer(client)
        self.run_cmd(client, "/dcc auto bob")
        self.assertTrue(any("accepted automatically" in text for text in client.shown))
        self.assertIn("bob", client.dcc.trusted.values())
        client.shown.clear()
        self.run_cmd(client, "/dcc auto")
        self.assertIn("bob", client.shown[0])
        client.shown.clear()
        self.run_cmd(client, "/dcc auto bob off")
        self.assertFalse(client.dcc.trusted)
        self.assertIn("No longer", client.shown[0])

    def test_help_and_usage_name_the_new_commands(self):
        client = make_client()
        self.assertIn("/dcc accept all", client.DCC_USAGE)
        self.assertIn("/dcc auto", client.DCC_USAGE)


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, **settings):
        host = Host()
        manager = DccManager(host, DccSettings(download_folder="/nonexistent/dcc", **settings))
        client = types.SimpleNamespace(server_name="Example", dcc=manager, shown=[], loop=None)
        client.show_text = lambda text, store=True: client.shown.append(text)
        client.dcc_accepted_text = lambda taken: f"Accepted {len(taken)} files.\n"
        gui = types.SimpleNamespace(clients={"Example": client}, irc_client=client)
        return DccWindow(gui), client, manager

    def test_the_button_is_off_until_a_file_offer_waits(self):
        async def go():
            window, client, manager = self.make()
            window.refresh()
            self.assertFalse(window.accept_all_button.isEnabled())
            await manager.offer_received("bob", f"CHAT chat {PUBLIC} 50000")
            window.refresh()
            self.assertFalse(window.accept_all_button.isEnabled())   # A chat doesn't count
            await manager.offer_received("bob", f"SEND a.epub {PUBLIC} 50000 2048")
            window.refresh()
            self.assertTrue(window.accept_all_button.isEnabled())
        asyncio.run(go())

    def test_the_question_names_who_and_how_much_and_no_changes_nothing(self):
        async def go():
            window, client, manager = self.make()
            for n in range(2):
                await manager.offer_received("bob", f"SEND b{n}.epub {PUBLIC} 50000 2048")
            await manager.offer_received("carol", f"SEND c.epub {PUBLIC} 50000 1024")
            window.refresh()
            with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as asked:
                window.accept_all()
            text = asked.call_args[0][2]
            self.assertIn("3 files", text)
            self.assertIn("bob on Example: 2 files", text)
            self.assertIn("carol on Example: 1 file ", text)
            self.assertIn("5.0 KB", text)
            self.assertEqual([t.state for t in manager.list()], ["offered"] * 3)
        asyncio.run(go())

    def test_yes_accepts_everything(self):
        async def go():
            window, client, manager = self.make(max_transfers=1)
            client.loop = asyncio.get_running_loop()
            for n in range(3):
                await manager.offer_received("bob", f"SEND b{n}.epub {PUBLIC} 50000 2048")
            window.refresh()
            with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                    mock.patch.object(DccManager, "_receive", new=_never):
                window.accept_all()
                await asyncio.sleep(0.05)
                self.assertEqual(sorted(t.state for t in manager.list()), ["connecting", "queued", "queued"])
                self.assertEqual(client.shown, ["Accepted 3 files.\n"])
                window.refresh()
                self.assertIn("2 queued", window.note.text())
                self.assertEqual(window.table.item(2, 8).text(), "Queued")
                manager.shutdown()
        asyncio.run(go())

    def test_an_offer_arriving_while_the_question_is_open_is_left_waiting(self):
        async def go():
            window, client, manager = self.make()
            client.loop = asyncio.get_running_loop()
            await manager.offer_received("bob", f"SEND a.epub {PUBLIC} 50000 2048")
            window.refresh()

            def answer(*args):  # The question runs its own event loop, so offers keep coming in
                late = manager.offer_received("carol", f"SEND late.epub {PUBLIC} 50000 1024")
                try:
                    late.send(None)
                except StopIteration:
                    pass
                return QMessageBox.StandardButton.Yes

            with mock.patch.object(QMessageBox, "question", new=answer), \
                    mock.patch.object(DccManager, "_receive", new=_never):
                window.accept_all()
                await asyncio.sleep(0.05)
                self.assertEqual({t.filename: t.state for t in manager.list()},
                                 {"a.epub": "connecting", "late.epub": "offered"})
                manager.shutdown()
        asyncio.run(go())

    def test_the_auto_button_asks_then_trusts_and_then_stops(self):
        async def go():
            window, client, manager = self.make()
            client.loop = asyncio.get_running_loop()
            await manager.offer_received("bob", f"SEND a.epub {PUBLIC} 50000 2048")
            window.refresh()
            window.table.selectRow(0)
            window.update_buttons()
            self.assertEqual(window.auto_button.text(), "Auto-Accept From bob")
            with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
                window.toggle_auto()
            self.assertFalse(manager.is_trusted("bob"))
            with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as asked, \
                    mock.patch.object(DccManager, "_receive", new=_never):
                window.toggle_auto()
                await asyncio.sleep(0.05)
                self.assertIn("until you quit", asked.call_args[0][2])
                self.assertTrue(manager.is_trusted("bob"))
                window.refresh()
                window.table.selectRow(0)
                window.update_buttons()
                self.assertEqual(window.auto_button.text(), "Stop Auto-Accepting bob")
                window.toggle_auto()   # No question to stop
                self.assertFalse(manager.is_trusted("bob"))
                manager.shutdown()
        asyncio.run(go())

    def test_the_auto_button_is_off_with_nothing_selected_or_for_a_chat(self):
        async def go():
            window, client, manager = self.make()
            window.refresh()
            self.assertFalse(window.auto_button.isEnabled())
            await manager.offer_received("bob", f"CHAT chat {PUBLIC} 50000")
            window.refresh()
            window.table.selectRow(0)
            window.update_buttons()
            self.assertFalse(window.auto_button.isEnabled())
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
