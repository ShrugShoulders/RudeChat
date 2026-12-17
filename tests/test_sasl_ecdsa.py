"""SASL ECDSA-NIST256P-CHALLENGE: the mechanism, key loading, mechanism choice and the client's exchange."""
import asyncio
import base64
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa, utils

from rudechat4.Client import rude_sasl as sasl

from test_sasl_client import RudeChatClient, make_client, feed, authenticate, failure

NOT_AVAILABLE = RudeChatClient is None


def pem(key, password=None):
    algorithm = serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, algorithm)


def verifies(public_key, challenge, signature):
    """Does ``signature`` sign ``challenge`` used directly as the digest?"""
    try:
        public_key.verify(signature, challenge, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        return True
    except InvalidSignature:
        return False


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path


class Mechanism(Files):
    def setUp(self):
        super().setUp()
        self.key = ec.generate_private_key(ec.SECP256R1())

    def test_the_exchange(self):
        mech = sasl.EcdsaChallenge("bob", self.key)
        self.assertEqual(mech.respond(b""), b"bob")
        challenge = os.urandom(32)
        signature = mech.respond(challenge)
        self.assertTrue(verifies(self.key.public_key(), challenge, signature))

    def test_the_signature_is_der(self):
        mech = sasl.EcdsaChallenge("bob", self.key)
        mech.respond(b"")
        r, s = utils.decode_dss_signature(mech.respond(os.urandom(32)))
        self.assertTrue(r > 0 and s > 0)

    def test_the_challenge_is_signed_directly_not_hashed_again(self):
        mech = sasl.EcdsaChallenge("bob", self.key)
        mech.respond(b"")
        challenge = os.urandom(32)
        signature = mech.respond(challenge)
        self.assertTrue(verifies(self.key.public_key(), challenge, signature))
        # Hashing the challenge first is what a server that expects the raw bytes would reject.
        with self.assertRaises(InvalidSignature):
            self.key.public_key().verify(signature, challenge, ec.ECDSA(hashes.SHA256()))

    def test_a_challenge_of_the_wrong_length_is_refused(self):
        for size in (0, 16, 31, 33, 64):
            mech = sasl.EcdsaChallenge("bob", self.key)
            mech.respond(b"")
            with self.assertRaises(sasl.SaslError):
                mech.respond(b"x" * size)

    def test_a_third_challenge_is_refused(self):
        mech = sasl.EcdsaChallenge("bob", self.key)
        mech.respond(b"")
        mech.respond(os.urandom(32))
        with self.assertRaises(sasl.SaslError):
            mech.respond(os.urandom(32))

    def test_a_missing_name_or_key_is_refused(self):
        with self.assertRaises(sasl.SaslError):
            sasl.EcdsaChallenge("", self.key)
        with self.assertRaises(sasl.SaslError):
            sasl.EcdsaChallenge("bob", None)

    def test_a_failure_does_not_count_as_a_password_try(self):
        self.assertFalse(sasl.EcdsaChallenge.password_based)

    def test_create_mechanism(self):
        mech = sasl.create_mechanism(sasl.ECDSA, "bob", "", ecdsa_key=self.key)
        self.assertIsInstance(mech, sasl.EcdsaChallenge)
        with self.assertRaises(sasl.SaslError):
            sasl.create_mechanism(sasl.ECDSA, "bob", "")

    def test_a_long_username_is_sent_whole(self):
        mech = sasl.EcdsaChallenge("bób", self.key)
        self.assertEqual(mech.respond(b""), "bób".encode())


class Keys(Files):
    def test_a_good_key_loads(self):
        key = ec.generate_private_key(ec.SECP256R1())
        loaded = sasl.load_ecdsa_key(self.write("k.pem", pem(key)))
        self.assertEqual(loaded.private_numbers(), key.private_numbers())

    def test_an_openssl_style_ec_key_loads(self):
        key = ec.generate_private_key(ec.SECP256R1())
        traditional = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                        serialization.NoEncryption())
        self.assertIsNotNone(sasl.load_ecdsa_key(self.write("k.pem", traditional)))

    def test_a_key_with_a_passphrase_is_refused_without_asking(self):
        key = ec.generate_private_key(ec.SECP256R1())
        with self.assertRaisesRegex(sasl.SaslError, "passphrase"):
            sasl.load_ecdsa_key(self.write("k.pem", pem(key, b"secret")))

    def test_other_curves_and_algorithms_are_refused(self):
        with self.assertRaisesRegex(sasl.SaslError, "P-256"):
            sasl.load_ecdsa_key(self.write("p384.pem", pem(ec.generate_private_key(ec.SECP384R1()))))
        with self.assertRaisesRegex(sasl.SaslError, "P-256"):
            sasl.load_ecdsa_key(self.write("rsa.pem", pem(rsa.generate_private_key(65537, 2048))))

    def test_garbage_and_missing_files_are_refused(self):
        with self.assertRaisesRegex(sasl.SaslError, "not a PEM"):
            sasl.load_ecdsa_key(self.write("junk.pem", b"not a key"))
        with self.assertRaisesRegex(sasl.SaslError, "Could not read"):
            sasl.load_ecdsa_key(os.path.join(self.dir.name, "missing.pem"))

    def test_a_public_certificate_is_not_a_private_key(self):
        key = ec.generate_private_key(ec.SECP256R1())
        public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        with self.assertRaises(sasl.SaslError):
            sasl.load_ecdsa_key(self.write("pub.pem", public))

    def test_the_public_key_text_is_the_compressed_point(self):
        key = ec.generate_private_key(ec.SECP256R1())
        raw = base64.b64decode(sasl.ecdsa_public_key_text(key))
        self.assertEqual(len(raw), 33)
        self.assertIn(raw[0], (2, 3))
        point = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        self.assertEqual(point.public_numbers(), key.public_key().public_numbers())

    def test_a_new_key_loads_and_is_p256(self):
        text = sasl.new_ecdsa_key_pem()
        key = sasl.load_ecdsa_key(self.write("new.pem", text.encode()))
        self.assertIsInstance(key.curve, ec.SECP256R1)
        self.assertNotEqual(text, sasl.new_ecdsa_key_pem())


class Choosing(unittest.TestCase):
    def test_auto_puts_ecdsa_after_external_and_before_scram(self):
        names, _ = sasl.build_candidates("auto", None, True, True, have_ecdsa_key=True)
        self.assertEqual(names, ["EXTERNAL", sasl.ECDSA, "SCRAM-SHA-512", "SCRAM-SHA-256", "SCRAM-SHA-1", "PLAIN"])

    def test_auto_without_a_key_skips_it(self):
        names, _ = sasl.build_candidates("auto", None, False, True)
        self.assertNotIn(sasl.ECDSA, names)

    def test_auto_follows_what_the_server_offers(self):
        names, _ = sasl.build_candidates("auto", ["PLAIN", sasl.ECDSA], False, True, have_ecdsa_key=True)
        self.assertEqual(names, [sasl.ECDSA, "PLAIN"])
        names, _ = sasl.build_candidates("auto", ["PLAIN"], False, True, have_ecdsa_key=True)
        self.assertEqual(names, ["PLAIN"])

    def test_a_fixed_choice_with_no_key_says_why(self):
        names, reason = sasl.build_candidates(sasl.ECDSA, [sasl.ECDSA], False, True)
        self.assertEqual(names, [])
        self.assertIn("ECDSA key file", reason)

    def test_a_fixed_choice_the_server_lacks(self):
        names, reason = sasl.build_candidates(sasl.ECDSA, ["PLAIN"], False, True, have_ecdsa_key=True)
        self.assertEqual(names, [])
        self.assertIn("does not offer", reason)

    def test_the_setting_accepts_it_in_any_case(self):
        names, _ = sasl.build_candidates("ecdsa-nist256p-challenge", None, False, False, have_ecdsa_key=True)
        self.assertEqual(names, [sasl.ECDSA])
        self.assertIn(sasl.ECDSA, sasl.SETTING_CHOICES)


@unittest.skipIf(NOT_AVAILABLE, "GUI dependencies are not installed")
class ClientExchange(Files):
    def setUp(self):
        super().setUp()
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.path = self.write("ecdsa.pem", pem(self.key))

    def ack(self, client, mechs):
        feed(client, f"CAP * LS :away-notify sasl={mechs}")
        client.sent.clear()
        feed(client, "CAP * ACK :sasl")

    def test_a_full_login(self):
        client = make_client(sasl_ecdsa_key=self.path, sasl_password="")
        self.ack(client, f"{sasl.ECDSA},PLAIN")
        self.assertEqual(client.sent, [f"AUTHENTICATE {sasl.ECDSA}"])
        authenticate(client, "+")
        self.assertEqual(base64.b64decode(client.sent[-1].split()[1]), b"bob")
        challenge = os.urandom(32)
        authenticate(client, base64.b64encode(challenge).decode())
        signature = base64.b64decode("".join(line.split()[1] for line in client.sent[2:]))
        self.assertTrue(verifies(self.key.public_key(), challenge, signature))

    def test_a_failure_falls_back_to_plain(self):
        client = make_client(sasl_ecdsa_key=self.path)
        self.ack(client, f"{sasl.ECDSA},PLAIN")
        authenticate(client, "+")
        self.assertTrue(failure(client, ":irc 904 me :SASL authentication failed"))
        self.assertEqual(client.sent[-1], "AUTHENTICATE PLAIN")

    def test_a_bad_challenge_stops_sasl_with_an_abort(self):
        client = make_client(sasl_ecdsa_key=self.path)
        self.ack(client, sasl.ECDSA)
        authenticate(client, "+")
        authenticate(client, base64.b64encode(b"too short").decode())
        self.assertEqual(client.sent[-1], "AUTHENTICATE *")
        self.assertTrue(any("stopped" in text for text in client.shown))

    def test_without_a_key_file_plain_is_used(self):
        client = make_client()
        self.ack(client, f"{sasl.ECDSA},PLAIN")
        self.assertEqual(client.sent, ["AUTHENTICATE PLAIN"])

    def test_a_key_that_does_not_load_is_reported_and_plain_is_used(self):
        client = make_client(sasl_ecdsa_key=self.write("bad.pem", b"nope"))
        self.ack(client, f"{sasl.ECDSA},PLAIN")
        self.assertEqual(client.sent, ["AUTHENTICATE PLAIN"])
        self.assertTrue(any("Could not use the SASL ECDSA key" in text for text in client.shown), client.shown)

    def test_no_username_means_no_ecdsa(self):
        client = make_client(sasl_ecdsa_key=self.path, sasl_username="", sasl_password="")
        self.ack(client, sasl.ECDSA)
        self.assertNotIn(f"AUTHENTICATE {sasl.ECDSA}", client.sent)

    def test_the_tilde_in_the_path_is_expanded(self):
        home = self.dir.name
        # Windows reads USERPROFILE for "~", the others read HOME.
        patch = mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home})
        patch.start()
        self.addCleanup(patch.stop)
        client = make_client(sasl_ecdsa_key="~/ecdsa.pem")
        client.load_sasl_ecdsa_key()
        self.assertIsNotNone(client.sasl_ecdsa_private)

    def test_a_new_connection_forgets_the_key(self):
        client = make_client(sasl_ecdsa_key=self.path)
        client.load_sasl_ecdsa_key()
        client.sasl_reset()
        self.assertIsNone(client.sasl_ecdsa_private)


@unittest.skipIf(NOT_AVAILABLE, "GUI dependencies are not installed")
class SaslKeyCommand(Files):
    def run_command(self, *words, key=""):
        client = make_client(sasl_ecdsa_key=key)
        client.cmd_saslkey(["/saslkey", *words])
        return client

    def test_new_makes_a_private_key_and_prints_the_pubkey_line(self):
        path = os.path.join(self.dir.name, "new.pem")
        client = self.run_command("new", path)
        if sys.platform != "win32":  # File modes are not used on Windows.
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        key = sasl.load_ecdsa_key(path)
        text = "".join(client.shown)
        self.assertIn(f"/msg NickServ SET PUBKEY {sasl.ecdsa_public_key_text(key)}", text)
        self.assertIn("Made a new ECDSA key", text)

    def test_new_never_overwrites(self):
        path = self.write("old.pem", b"keep me")
        client = self.run_command("new", path)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"keep me")
        self.assertIn("already exists", "".join(client.shown))

    def test_new_in_a_missing_folder_says_so(self):
        client = self.run_command("new", os.path.join(self.dir.name, "no", "such", "k.pem"))
        self.assertIn("Could not create", "".join(client.shown))

    def test_show_prints_the_configured_key(self):
        key = ec.generate_private_key(ec.SECP256R1())
        path = self.write("k.pem", pem(key))
        client = self.run_command(key=path)
        self.assertIn(f"SET PUBKEY {sasl.ecdsa_public_key_text(key)}", "".join(client.shown))

    def test_show_with_no_key_set(self):
        self.assertIn("No SASL ECDSA key file", "".join(self.run_command().shown))

    def test_show_with_a_bad_key_says_why(self):
        client = self.run_command(key=self.write("bad.pem", b"nope"))
        self.assertIn("not a PEM", "".join(client.shown))

    def test_usage(self):
        self.assertIn("Usage", "".join(self.run_command("new").shown))
        self.assertIn("Usage", "".join(self.run_command("other").shown))

    def test_the_private_key_is_never_shown(self):
        path = os.path.join(self.dir.name, "n.pem")
        text = "".join(self.run_command("new", path).shown)
        self.assertNotIn("PRIVATE KEY", text)


if __name__ == "__main__":
    unittest.main()
