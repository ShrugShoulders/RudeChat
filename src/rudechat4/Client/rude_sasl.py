#!/usr/bin/env python3
"""SASL mechanisms for the IRC ``AUTHENTICATE`` exchange.

This module only deals with bytes and strings. It never touches a socket or the GUI, so it
can be tested on its own. ``RudeChatClient`` owns the conversation: it sends
``AUTHENTICATE <mechanism>``, feeds every server line to a ``ChallengeReader``, passes each
complete challenge to ``Mechanism.respond`` and sends the answer back with
``encode_authenticate``.

Mechanisms: PLAIN, EXTERNAL (TLS client certificate), ECDSA-NIST256P-CHALLENGE (an Atheme
extension: a P-256 key signs a challenge) and SCRAM-SHA-1, SCRAM-SHA-256 and SCRAM-SHA-512
(RFC 5802 and RFC 7677, without channel binding).
"""
import base64
import hashlib
import hmac
import secrets
import stringprep
import unicodedata

CHUNK_SIZE = 400            # IRCv3: each AUTHENTICATE line carries at most 400 base64 characters.
MAX_CHALLENGE_CHARS = 16384  # A server that sends more than this is misbehaving.
MAX_SCRAM_ITERATIONS = 1_000_000

ECDSA = 'ECDSA-NIST256P-CHALLENGE'
ECDSA_CHALLENGE_BYTES = 32

# Strongest first. EXTERNAL and ECDSA need no password, so they go first when a certificate or key is set.
PREFERENCE = ('EXTERNAL', ECDSA, 'SCRAM-SHA-512', 'SCRAM-SHA-256', 'SCRAM-SHA-1', 'PLAIN')
SETTING_CHOICES = ('auto',) + PREFERENCE


class SaslError(Exception):
    """The exchange cannot continue. The message is safe to show to the user."""


# ---------------------------------------------------------------------------
# Wire format
# ---------------------------------------------------------------------------

def encode_authenticate(payload):
    """Return the parameters of the ``AUTHENTICATE`` lines that carry ``payload``.

    An empty payload is a single ``+``. A payload whose base64 length is an exact multiple
    of 400 needs a closing ``+`` so the server knows it has ended.
    """
    if not payload:
        return ['+']
    text = base64.b64encode(payload).decode('ascii')
    parts = [text[i:i + CHUNK_SIZE] for i in range(0, len(text), CHUNK_SIZE)]
    if len(parts[-1]) == CHUNK_SIZE:
        parts.append('+')
    return parts


class ChallengeReader:
    """Joins the 400 character pieces of a server challenge and decodes them."""

    def __init__(self):
        self.parts = []
        self.size = 0

    def reset(self):
        self.parts = []
        self.size = 0

    def feed(self, param):
        """Take one ``AUTHENTICATE`` parameter.

        Returns the decoded challenge once it is complete (``b''`` for an empty one), or
        ``None`` while more pieces are expected.
        """
        if param != '+':
            self.parts.append(param)
            self.size += len(param)
            if self.size > MAX_CHALLENGE_CHARS:
                self.reset()
                raise SaslError("The server sent an oversized SASL challenge.")
            if len(param) == CHUNK_SIZE:
                return None
        text = ''.join(self.parts)
        self.reset()
        try:
            return base64.b64decode(text, validate=True) if text else b''
        except ValueError:
            raise SaslError("The server sent a SASL challenge that is not valid base64.")


# ---------------------------------------------------------------------------
# SASLprep (RFC 4013), used for SCRAM user names and passwords
# ---------------------------------------------------------------------------

def saslprep(text):
    """Normalise ``text`` the way RFC 4013 describes. Raises ``SaslError`` for forbidden characters."""
    mapped = []
    for char in text:
        if stringprep.in_table_b1(char):
            continue
        mapped.append(' ' if stringprep.in_table_c12(char) else char)
    result = unicodedata.normalize('NFKC', ''.join(mapped))
    if not result:
        return result

    prohibited = (stringprep.in_table_c12, stringprep.in_table_c21, stringprep.in_table_c22,
                  stringprep.in_table_c3, stringprep.in_table_c4, stringprep.in_table_c5,
                  stringprep.in_table_c6, stringprep.in_table_c7, stringprep.in_table_c8,
                  stringprep.in_table_c9, stringprep.in_table_a1)
    for char in result:
        if any(table(char) for table in prohibited):
            raise SaslError("The SASL user name or password contains a character SASLprep forbids.")

    has_rand_al = any(stringprep.in_table_d1(char) for char in result)
    if has_rand_al:
        if any(stringprep.in_table_d2(char) for char in result):
            raise SaslError("The SASL user name or password mixes left-to-right and right-to-left text.")
        if not (stringprep.in_table_d1(result[0]) and stringprep.in_table_d1(result[-1])):
            raise SaslError("The SASL user name or password has right-to-left text that does not start and end with it.")
    return result


# ---------------------------------------------------------------------------
# Mechanisms
# ---------------------------------------------------------------------------

class Mechanism:
    """One SASL exchange. ``respond`` is called once per server challenge."""
    name = ''
    password_based = False  # True when a failure may mean a wrong password, so we must not retry with it.

    def respond(self, challenge):
        raise NotImplementedError


class Plain(Mechanism):
    name = 'PLAIN'
    password_based = True

    def __init__(self, username, password):
        self.username = username
        self.password = password
        self.sent = False

    def respond(self, challenge):
        if self.sent:
            raise SaslError("The server sent an unexpected PLAIN challenge.")
        self.sent = True
        return f"{self.username}\0{self.username}\0{self.password}".encode('utf-8')


class External(Mechanism):
    """Log in with the TLS client certificate. The identity comes from the certificate."""
    name = 'EXTERNAL'

    def __init__(self, authzid=''):
        self.authzid = authzid
        self.sent = False

    def respond(self, challenge):
        if self.sent:
            raise SaslError("The server sent an unexpected EXTERNAL challenge.")
        self.sent = True
        return self.authzid.encode('utf-8')


def _crypto():
    """The ``cryptography`` pieces ECDSA needs. They are imported late, so the other mechanisms work without the package."""
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec, utils
    except ImportError:
        raise SaslError(f"{ECDSA} needs the 'cryptography' package. Install it with: pip install cryptography")
    return hashes, serialization, ec, utils


def load_ecdsa_key(path):
    """Read a PEM private key from ``path``. It must be an unencrypted NIST P-256 (prime256v1) key."""
    hashes, serialization, ec, utils = _crypto()
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError as e:
        raise SaslError(f"Could not read the ECDSA key file: {e.strerror or type(e).__name__}.")
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except TypeError:
        raise SaslError("The ECDSA key file has a passphrase. It must be a PEM key without one.")
    except ValueError:
        raise SaslError("The ECDSA key file is not a PEM private key.")
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise SaslError("The ECDSA key must be a NIST P-256 key (prime256v1).")
    return key


def new_ecdsa_key_pem():
    """A new P-256 private key as PEM text (PKCS#8, no passphrase)."""
    hashes, serialization, ec, utils = _crypto()
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode('ascii')


def ecdsa_public_key_text(key):
    """The public key as services want it for ``SET PUBKEY``: the compressed point, base64."""
    hashes, serialization, ec, utils = _crypto()
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.CompressedPoint)
    return base64.b64encode(raw).decode('ascii')


class EcdsaChallenge(Mechanism):
    """ECDSA-NIST256P-CHALLENGE, as Atheme services implement it.

    The client sends the account name. The server answers with a 32 byte challenge. The client signs
    those bytes directly (they are used as the digest, not hashed again) and sends the DER signature.
    """
    name = ECDSA

    def __init__(self, username, key):
        if not username:
            raise SaslError(f"{ECDSA} needs a SASL username (the account name).")
        if key is None:
            raise SaslError(f"{ECDSA} needs an ECDSA key file.")
        self.username = username
        self.key = key
        self.step = 0

    def respond(self, challenge):
        if self.step == 0:
            self.step = 1
            return self.username.encode('utf-8')
        if self.step == 1:
            if len(challenge) != ECDSA_CHALLENGE_BYTES:
                raise SaslError(f"The server sent a {len(challenge)} byte ECDSA challenge, not {ECDSA_CHALLENGE_BYTES}.")
            self.step = 2
            hashes, serialization, ec, utils = _crypto()
            return self.key.sign(challenge, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        raise SaslError("The server sent an unexpected ECDSA challenge.")


class Scram(Mechanism):
    """SCRAM (RFC 5802) with SHA-1, SHA-256 or SHA-512 and no channel binding."""
    password_based = True
    HASHES = {'SCRAM-SHA-1': 'sha1', 'SCRAM-SHA-256': 'sha256', 'SCRAM-SHA-512': 'sha512'}

    def __init__(self, name, username, password, nonce=None):
        if name not in self.HASHES:
            raise SaslError(f"{name} is not a SCRAM mechanism.")
        self.name = name
        self.hash_name = self.HASHES[name]
        user = saslprep(username).replace('=', '=3D').replace(',', '=2C')
        self.password = saslprep(password).encode('utf-8')
        self.nonce = nonce or secrets.token_urlsafe(24)
        self.first_bare = f"n={user},r={self.nonce}"
        self.step = 0
        self.expected_signature = None

    def _hmac(self, key, message):
        return hmac.new(key, message, self.hash_name).digest()

    @staticmethod
    def _attributes(message):
        attributes = {}
        for part in message.split(','):
            key, separator, value = part.partition('=')
            if separator and len(key) == 1:
                attributes[key] = value
        return attributes

    def respond(self, challenge):
        step = self.step
        self.step += 1
        if step == 0:
            return f"n,,{self.first_bare}".encode('utf-8')
        if step == 1:
            return self._client_final(challenge)
        if step == 2:
            self._check_server_final(challenge)
            return b''
        raise SaslError("The server sent an unexpected SCRAM challenge.")

    def _client_final(self, challenge):
        try:
            server_first = challenge.decode('utf-8')
        except UnicodeDecodeError:
            raise SaslError("The SCRAM server message is not valid UTF-8.")
        attributes = self._attributes(server_first)
        if 'e' in attributes:
            raise SaslError(f"The server refused SCRAM: {attributes['e']}.")
        if 'm' in attributes:
            raise SaslError("The server requires a SCRAM extension this client does not support.")
        nonce = attributes.get('r', '')
        if not nonce.startswith(self.nonce) or len(nonce) == len(self.nonce):
            raise SaslError("The SCRAM server nonce does not extend ours.")
        try:
            salt = base64.b64decode(attributes['s'], validate=True)
            iterations = int(attributes['i'])
        except (KeyError, ValueError):
            raise SaslError("The SCRAM server message is missing a valid salt or iteration count.")
        if not 1 <= iterations <= MAX_SCRAM_ITERATIONS:
            raise SaslError("The SCRAM iteration count is outside the range this client accepts.")

        salted = hashlib.pbkdf2_hmac(self.hash_name, self.password, salt, iterations)
        client_key = self._hmac(salted, b"Client Key")
        stored_key = hashlib.new(self.hash_name, client_key).digest()
        final_without_proof = f"c=biws,r={nonce}"
        auth_message = f"{self.first_bare},{server_first},{final_without_proof}".encode('utf-8')
        client_signature = self._hmac(stored_key, auth_message)
        proof = bytes(a ^ b for a, b in zip(client_key, client_signature))
        self.expected_signature = self._hmac(self._hmac(salted, b"Server Key"), auth_message)
        return f"{final_without_proof},p={base64.b64encode(proof).decode('ascii')}".encode('utf-8')

    def _check_server_final(self, challenge):
        try:
            attributes = self._attributes(challenge.decode('utf-8'))
        except UnicodeDecodeError:
            raise SaslError("The SCRAM server message is not valid UTF-8.")
        if 'e' in attributes:
            raise SaslError(f"The server refused SCRAM: {attributes['e']}.")
        try:
            signature = base64.b64decode(attributes['v'], validate=True)
        except (KeyError, ValueError):
            raise SaslError("The SCRAM server did not send a valid signature.")
        if not hmac.compare_digest(signature, self.expected_signature):
            raise SaslError("The SCRAM server signature is wrong. The server may not know your password.")


# ---------------------------------------------------------------------------
# Choosing a mechanism
# ---------------------------------------------------------------------------

def parse_mechanisms(value):
    """Turn the value of ``sasl=`` in ``CAP LS`` (or a 908 list) into a list.

    Returns ``None`` when the server did not list any, which means "unknown".
    """
    names = [name.strip().upper() for name in (value or '').split(',') if name.strip()]
    return names or None


def build_candidates(setting, server_mechs, have_cert, have_password, have_ecdsa_key=False):
    """Return ``(mechanisms to try in order, reason when the list is empty)``."""
    setting = (setting or 'auto').strip()
    wanted = setting.upper() if setting.lower() != 'auto' else 'AUTO'
    if wanted != 'AUTO' and wanted not in PREFERENCE:
        return [], f"'{setting}' is not a SASL mechanism this client knows. Use one of: {', '.join(SETTING_CHOICES)}."

    def usable(name):
        if name == 'EXTERNAL':
            return have_cert
        if name == ECDSA:
            return have_ecdsa_key
        return have_password

    names = list(PREFERENCE) if wanted == 'AUTO' else [wanted]
    candidates = []
    for name in names:
        if server_mechs is not None and name not in server_mechs:
            continue
        if usable(name):
            candidates.append(name)
    if candidates:
        return candidates, ''

    if wanted == 'AUTO':
        if server_mechs is not None and not any(name in server_mechs for name in PREFERENCE):
            return [], f"The server only offers {', '.join(server_mechs)}, and this client supports none of those."
        return [], "SASL needs a SASL username and password, a client certificate for EXTERNAL, or an ECDSA key file."
    if server_mechs is not None and wanted not in server_mechs:
        return [], f"The server does not offer {wanted}. It offers: {', '.join(server_mechs)}."
    if wanted == 'EXTERNAL':
        return [], "EXTERNAL needs a client certificate. Set the SASL certificate file."
    if wanted == ECDSA:
        return [], f"{ECDSA} needs a SASL username and an ECDSA key file that loads. Set the SASL ECDSA key file."
    return [], f"{wanted} needs a SASL username and password."


def create_mechanism(name, username, password, ecdsa_key=None):
    """Build the mechanism object for ``name``."""
    if name == 'EXTERNAL':
        return External()
    if name == ECDSA:
        return EcdsaChallenge(username, ecdsa_key)
    if name == 'PLAIN':
        return Plain(username, password)
    return Scram(name, username, password)
