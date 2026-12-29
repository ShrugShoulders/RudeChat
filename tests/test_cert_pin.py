"""Trusting one server's certificate by its fingerprint. A real TLS server runs on localhost with a self-signed
certificate that openssl makes for the test, so the tests are skipped where openssl is missing.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import os
import shutil
import ssl
import subprocess
import tempfile
import unittest
from types import SimpleNamespace

from rudechat4.Client.client_connection import CertificateRejected
from rudechat4.Util import cert_pin, config_store
from settings_helper import save, temporary_settings
from test_capabilities import RudeChatClient

OPENSSL = shutil.which("openssl")


class Fingerprints(unittest.TestCase):
    DIGITS = "ba b0 8a ad 22 48 ab 26 4e 31 1c 4e d7 40 d5 7a b5 b9 b6 ad 8f b7 e1 ec a5 af 0f fe c8 aa 9a f8".replace(" ", "")

    def test_any_spelling_is_read(self):
        pretty = cert_pin.pretty(self.DIGITS)
        for text in (pretty, pretty.lower(), self.DIGITS, "SHA256:" + pretty, "SHA256 Fingerprint=" + pretty, f"  {pretty}\n"):
            self.assertEqual(cert_pin.normalise(text), self.DIGITS, text)

    def test_other_text_is_refused(self):
        for text in ("", None, "abc", self.DIGITS[:-2], self.DIGITS + "00", "zz" * 32):
            self.assertIsNone(cert_pin.normalise(text), text)

    def test_same_compares_whatever_the_spelling(self):
        self.assertTrue(cert_pin.same(cert_pin.pretty(self.DIGITS), self.DIGITS.upper()))
        self.assertFalse(cert_pin.same(self.DIGITS, "00" * 32))
        self.assertFalse(cert_pin.same("", ""))

    def test_the_fingerprint_is_the_sha256_of_the_der_bytes(self):
        self.assertEqual(cert_pin.of_certificate(b"abc"),
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


@unittest.skipIf(OPENSSL is None or RudeChatClient is None, "openssl or the GUI dependencies are missing")
class Pinned(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.certs = []
        for number in (1, 2):
            key, cert = (os.path.join(cls.folder.name, f"{name}{number}.pem") for name in ("key", "cert"))
            subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                            "-days", "30", "-subj", f"/CN=rudechat-test-{number}"], check=True, capture_output=True)
            der = ssl.PEM_cert_to_DER_cert(open(cert).read())
            cls.certs.append((key, cert, cert_pin.of_certificate(der)))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    async def asyncSetUp(self):
        temporary_settings(self)
        save("Home", "[IRC]\nserver_name = Home\nserver = localhost\nport = 1\nnickname = n\nssl_enabled = True\n")
        self.servers = []

    async def asyncTearDown(self):
        for server in self.servers:
            server.close()
            await server.wait_closed()

    async def serve(self, number=0):
        key, cert, _ = self.certs[number]
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        async def hang_up(reader, writer):
            writer.close()
        server = await asyncio.start_server(hang_up, "127.0.0.1", 0, ssl=context)
        self.servers.append(server)
        return server.sockets[0].getsockname()[1]

    def client(self, port, trusted="", answer=True):
        client = RudeChatClient.__new__(RudeChatClient)
        client.server, client.port, client.server_name, client.config = "127.0.0.1", port, "Home", "Home"
        client.proxy_type, client.cert_fingerprint, client.ignore_cert = "none", trusted, False
        client.ssl_enabled, client.znc_connection, client.server_password = True, False, None
        client.writer = client.reader = None
        client.shown, client.asked = [], []
        client.add_server_message = lambda text, in_view=False: client.shown.append(text)
        client.show_text = lambda text, **kw: client.shown.append(text)
        client.sts_undo = client.sts_apply = lambda: None
        client.refresh_connection_settings = lambda config: []
        client.load_sasl_client_cert = lambda context: None
        client.sasl_cert_loaded = False

        def ask(*args):
            client.asked.append(args)
            future = asyncio.get_running_loop().create_future()
            future.set_result(answer)
            return future
        client.gui = SimpleNamespace(ask_trust_certificate=ask)
        return client

    async def test_the_pinned_certificate_connects_with_no_prompt(self):
        port = await self.serve(0)
        client = self.client(port, cert_pin.pretty(self.certs[0][2]))
        await client.connect_to_server("Home")
        self.assertIsNotNone(client.writer)
        self.assertEqual(client.asked, [])
        await client.close_connection()

    async def test_another_certificate_is_refused_and_both_fingerprints_are_shown(self):
        port = await self.serve(1)
        client = self.client(port, cert_pin.pretty(self.certs[0][2]))
        with self.assertRaises(CertificateRejected) as caught:
            await client.connect_to_server("Home")
        self.assertIsNone(client.writer)
        message = str(caught.exception)
        self.assertIn(cert_pin.pretty(self.certs[0][2]), message)
        self.assertIn(cert_pin.pretty(self.certs[1][2]), message)

    async def test_a_badly_written_fingerprint_is_refused_with_advice(self):
        port = await self.serve(0)
        client = self.client(port, "not a fingerprint")
        with self.assertRaises(CertificateRejected) as caught:
            await client.connect_to_server("Home")
        self.assertIn("isn't a SHA-256 fingerprint", str(caught.exception))

    async def test_an_untrusted_certificate_is_offered_and_trusting_saves_it(self):
        port = await self.serve(0)
        client = self.client(port, answer=True)
        await client.connect_to_server("Home")
        self.assertIsNotNone(client.writer)
        (name, host, shown_port, reason, fingerprint), = client.asked
        self.assertEqual((name, host, shown_port), ("Home", "127.0.0.1", port))
        self.assertEqual(fingerprint, cert_pin.pretty(self.certs[0][2]))
        self.assertIn("self", reason.lower())
        saved = config_store.read_server_settings("Home").get("IRC", "cert_fingerprint")
        self.assertEqual(saved, cert_pin.pretty(self.certs[0][2]))
        self.assertEqual(client.cert_fingerprint, saved)
        await client.close_connection()

    async def test_declining_saves_nothing_and_does_not_connect(self):
        port = await self.serve(0)
        client = self.client(port, answer=False)
        with self.assertRaises(CertificateRejected) as caught:
            await client.connect_to_server("Home")
        self.assertIsNone(client.writer)
        self.assertIn("Nothing was saved", str(caught.exception))
        self.assertEqual(config_store.read_server_settings("Home").get("IRC", "cert_fingerprint"), "")

    async def test_ignore_cert_alone_still_connects_with_no_prompt(self):
        port = await self.serve(0)
        client = self.client(port)
        client.ignore_cert = True
        await client.connect_to_server("Home")
        self.assertIsNotNone(client.writer)
        self.assertEqual(client.asked, [])
        await client.close_connection()

    async def test_a_pin_wins_over_ignore_cert(self):
        port = await self.serve(1)
        client = self.client(port, cert_pin.pretty(self.certs[0][2]))
        client.ignore_cert = True
        with self.assertRaises(CertificateRejected):
            await client.connect_to_server("Home")


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class Prompt(unittest.IsolatedAsyncioTestCase):
    def window(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QWidget
        from rudechat4.GUI.gui_windows import WindowsMixin

        class Window(WindowsMixin, QWidget):
            pass
        self.app = QApplication.instance() or QApplication([])
        window = Window()
        self.addCleanup(window.deleteLater)
        return window

    def box(self):
        from PyQt6.QtWidgets import QMessageBox
        return next(w for w in self.app.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible())

    async def answer(self, button_text):
        window = self.window()
        future = window.ask_trust_certificate("Home", "irc.example", 6697, "self-signed certificate", "AA:BB")
        self.app.processEvents()
        box = self.box()
        self.assertIn("AA:BB", box.informativeText())
        self.assertIn("self-signed certificate", box.text())
        next(b for b in box.buttons() if b.text() == button_text).click()
        self.app.processEvents()
        return await asyncio.wait_for(future, 2)

    async def test_trust_answers_true(self):
        self.assertTrue(await self.answer("Trust This Certificate"))

    async def test_dont_connect_answers_false(self):
        self.assertFalse(await self.answer("Don't Connect"))

    async def test_closing_the_box_answers_false(self):
        window = self.window()
        future = window.ask_trust_certificate("Home", "irc.example", 6697, "expired", "AA:BB")
        self.app.processEvents()
        self.box().close()
        self.app.processEvents()
        self.assertFalse(await asyncio.wait_for(future, 2))


if __name__ == "__main__":
    unittest.main()
