"""Drive RudeChatClient's SASL handlers with scripted server lines. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import base64
import hashlib
import hmac
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import irctokens

try:
    from rudechat4.rude_client import RudeChatClient
except ImportError as e:  # PyQt6 or another GUI dependency is missing.
    RudeChatClient = None
    IMPORT_ERROR = e


class FakeGui:
    irc_client = None

    def scroll_on_channel_click(self):
        pass


def make_client(**settings):
    client = RudeChatClient.__new__(RudeChatClient)
    client.sent = []
    client.shown = []
    client.log_on = False
    client.gui = FakeGui()
    client.server_name = "test"
    client.ssl_enabled = True
    client.znc_connection = False
    client.away_notify = client.account_notify = client.extended_join = False
    client.sasl_enabled = True
    client.sasl_username = "bob"
    client.sasl_password = "pencil"
    client.sasl_mechanism = "auto"
    client.sasl_cert = ""
    client.sasl_key = ""
    client.sasl_ecdsa_key = ""
    client.sasl_cert_loaded = False
    client.__dict__.update(settings)
    client.cap_reset()
    client.sasl_reset()

    async def send_message(message):
        client.sent.append(message)
        return True

    client.send_message = send_message
    client.show_text = lambda text, store=True: client.shown.append(text)
    client.add_server_message = lambda text, in_view=False: client.shown.append(text)
    client.current_channel, client.motd_dict, client.solicited = '', {}, {}
    return client


def feed(client, line, method="prtcl_CAP"):
    tokens = irctokens.tokenise(line)
    return asyncio.run(getattr(client, method)(tokens))


def authenticate(client, param):
    feed(client, f"AUTHENTICATE {param}", "prtcl_AUTHENTICATE")


def failure(client, line):
    return asyncio.run(client.sasl_try_next(irctokens.tokenise(line)))


def server_scram(password, client_first, nonce_suffix="srv", salt=b"saltsalt", iterations=4096, h="sha256"):
    """The server half of SCRAM, used to check the client's messages."""
    bare = client_first[3:]
    attrs = dict(p.split("=", 1) for p in bare.split(","))
    nonce = attrs["r"] + nonce_suffix
    server_first = f"r={nonce},s={base64.b64encode(salt).decode()},i={iterations}"
    salted = hashlib.pbkdf2_hmac(h, password.encode(), salt, iterations)

    def mac(key, msg):
        return hmac.new(key, msg, h).digest()

    def verify(client_final):
        without_proof, _, proof = client_final.rpartition(",p=")
        auth = f"{bare},{server_first},{without_proof}".encode()
        client_key = mac(salted, b"Client Key")
        stored = hashlib.new(h, client_key).digest()
        signature = mac(stored, auth)
        expected = bytes(a ^ b for a, b in zip(client_key, signature))
        if base64.b64decode(proof) != expected:
            return None
        return "v=" + base64.b64encode(mac(mac(salted, b"Server Key"), auth)).decode()

    return server_first, verify


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are not installed")
class ClientSasl(unittest.TestCase):
    def ack_sasl(self, client, ls_value="sasl=PLAIN,SCRAM-SHA-256"):
        feed(client, f"CAP * LS :away-notify {ls_value}")
        client.sent.clear()
        feed(client, "CAP * ACK :sasl")

    def test_multiline_ls_waits_for_the_last_line(self):
        client = make_client()
        feed(client, "CAP * LS * :away-notify sasl=PLAIN")
        self.assertEqual(client.sent, [])
        feed(client, "CAP * LS :account-notify")
        self.assertIn("CAP REQ :sasl", client.sent)
        self.assertEqual(client.sasl_server_mechs, ["PLAIN"])

    def test_scram_full_exchange(self):
        client = make_client()
        self.ack_sasl(client)
        self.assertEqual(client.sent, ["AUTHENTICATE SCRAM-SHA-256"])
        authenticate(client, "+")
        first = base64.b64decode(client.sent[-1].split()[1]).decode()
        server_first, verify = server_scram("pencil", first)
        authenticate(client, base64.b64encode(server_first.encode()).decode())
        final = base64.b64decode(client.sent[-1].split()[1]).decode()
        server_final = verify(final)
        self.assertIsNotNone(server_final)
        authenticate(client, base64.b64encode(server_final.encode()).decode())
        self.assertEqual(client.sent[-1], "AUTHENTICATE +")

    def test_wrong_server_signature_aborts_without_retry(self):
        client = make_client()
        self.ack_sasl(client)
        authenticate(client, "+")
        first = base64.b64decode(client.sent[-1].split()[1]).decode()
        server_first, _ = server_scram("pencil", first)
        authenticate(client, base64.b64encode(server_first.encode()).decode())
        authenticate(client, base64.b64encode(b"v=" + base64.b64encode(b"x" * 32)).decode())
        self.assertEqual(client.sent[-1], "AUTHENTICATE *")
        client.sent.clear()
        self.assertFalse(failure(client, ":srv 906 bob :SASL authentication aborted"))
        self.assertEqual(client.sent, [])

    def test_rejected_mechanism_falls_back_to_plain(self):
        client = make_client()
        self.ack_sasl(client)
        self.assertTrue(failure(client, ":srv 904 bob :SASL authentication failed"))
        self.assertEqual(client.sent[-1], "AUTHENTICATE PLAIN")
        authenticate(client, "+")
        payload = base64.b64decode(client.sent[-1].split()[1])
        self.assertEqual(payload, b"bob\0bob\0pencil")

    def test_a_locked_nick_is_final(self):
        client = make_client()
        self.ack_sasl(client)
        client.sent.clear()
        self.assertFalse(failure(client, ":srv 902 bob :You must use a nick assigned to you"))
        self.assertEqual(client.sent, [])

    def test_a_locked_nick_ends_the_sasl_wait_during_registration(self):
        client = make_client()
        self.ack_sasl(client)
        client.sent.clear()
        client.znc_connection = False
        client.use_nickserv_auth = False
        client.use_auto_join = False
        client.shown = []
        client.show_text = lambda text, store=True: client.shown.append(text)
        chunks = [b":srv 902 bob :You must use a nick assigned to you\r\n", b""]

        class Reader:
            async def read(self, size):
                return chunks.pop(0)

        client.reader = Reader()
        with self.assertRaises(ConnectionError):
            asyncio.run(client._await_welcome_message())
        self.assertIn("CAP END", client.sent)
        self.assertTrue(any("SASL authentication failed (902)" in text for text in client.shown))

    def test_wrong_password_is_not_retried(self):
        client = make_client()
        self.ack_sasl(client)
        authenticate(client, "+")  # The server started the SCRAM exchange, so it knows the mechanism.
        client.sent.clear()
        self.assertFalse(failure(client, ":srv 904 bob :SASL authentication failed"))
        self.assertEqual(client.sent, [])

    def test_908_removes_unsupported_candidates(self):
        client = make_client()
        self.ack_sasl(client, "sasl")
        client.sasl_update_server_mechs(irctokens.tokenise(":srv 908 bob PLAIN :are available SASL mechanisms"))
        self.assertEqual(client.sasl_candidates, ["PLAIN"])

    def test_long_plain_payload_is_chunked(self):
        client = make_client(sasl_username="u" * 300, sasl_mechanism="PLAIN")
        self.ack_sasl(client, "sasl=PLAIN")
        authenticate(client, "+")
        lines = client.sent[1:]
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(l.split()[1]) <= 400 for l in lines))

    def test_external_needs_a_loaded_certificate(self):
        client = make_client(sasl_mechanism="EXTERNAL", sasl_password="")
        self.ack_sasl(client, "sasl=EXTERNAL")
        self.assertTrue(client.sasl_gave_up)
        self.assertEqual(client.sent[-1], "CAP END")

    def test_external_with_certificate(self):
        client = make_client(sasl_mechanism="EXTERNAL", sasl_password="", sasl_cert_loaded=True)
        self.ack_sasl(client, "sasl=EXTERNAL,PLAIN")
        self.assertEqual(client.sent, ["AUTHENTICATE EXTERNAL"])
        authenticate(client, "+")
        self.assertEqual(client.sent[-1], "AUTHENTICATE +")

    def test_state_resets_between_connections(self):
        client = make_client()
        self.ack_sasl(client)
        client.sasl_reset()
        self.assertFalse(client.sasl_started)
        self.assertIsNone(client.sasl_server_mechs)


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class SaslOffTheLoop(unittest.TestCase):
    def test_a_slow_challenge_does_not_block_the_event_loop(self):
        import threading
        import time

        client = make_client()
        threads = []

        class Slow:
            name = "SCRAM-SHA-256"
            password_based = True

            def respond(self, challenge):
                threads.append(threading.get_ident())
                time.sleep(0.3)  # Stands in for a large PBKDF2.
                return b"payload"

        client.sasl_mech = Slow()
        ticks = []

        async def run():
            async def ticker():
                while True:
                    ticks.append(time.monotonic())
                    await asyncio.sleep(0.02)
            task = asyncio.create_task(ticker())
            await asyncio.sleep(0)
            await client.prtcl_AUTHENTICATE(irctokens.tokenise("AUTHENTICATE +"))
            task.cancel()

        asyncio.run(run())
        self.assertNotEqual(threads[0], threading.get_ident())
        self.assertGreater(len(ticks), 5)  # The loop kept running during the 0.3 s of work.
        self.assertEqual(client.sent, ["AUTHENTICATE cGF5bG9hZA=="])

    def test_a_refused_challenge_still_stops_the_exchange(self):
        client = make_client()
        self.ack_sasl_mech(client)
        authenticate(client, "+")
        authenticate(client, base64.b64encode(b"r=zzz,s=c2FsdA==,i=4096").decode())
        self.assertEqual(client.sent[-1], "AUTHENTICATE *")
        self.assertTrue(client.sasl_stop)

    @staticmethod
    def ack_sasl_mech(client):
        feed(client, "CAP * LS :sasl=SCRAM-SHA-256")
        client.sent.clear()
        feed(client, "CAP * ACK :sasl")
