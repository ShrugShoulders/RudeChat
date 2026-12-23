"""Certificate fingerprints, for trusting one server's own certificate (usually a self-signed one).

A fingerprint here is the SHA-256 of the certificate in DER form, written as 64 hex digits. The settings hold it with
colons, as ``openssl x509 -fingerprint -sha256`` prints it, but any case, and with or without separators, is read.
"""
import hashlib
import hmac
import re


def normalise(text):
    """The 64 lower-case hex digits in ``text``, or None when it isn't a SHA-256 fingerprint."""
    text = (text or "").rpartition("=")[2]  # openssl prints "SHA256 Fingerprint=AA:BB:..."
    digits = re.sub(r"[\s:.-]", "", text).lower()
    if digits.startswith("sha256"):
        digits = digits[6:]
    return digits if re.fullmatch(r"[0-9a-f]{64}", digits) else None


def pretty(digits):
    """``AA:BB:...`` for 64 hex digits."""
    digits = digits.upper()
    return ":".join(digits[i:i + 2] for i in range(0, len(digits), 2))


def of_certificate(der):
    """The fingerprint (64 hex digits) of a certificate given as DER bytes."""
    return hashlib.sha256(der).hexdigest()


def of_connection(writer):
    """The fingerprint of the certificate the server showed on ``writer``, or None when there is none (no TLS)."""
    ssl_object = writer.get_extra_info("ssl_object") if writer is not None else None
    der = ssl_object.getpeercert(binary_form=True) if ssl_object is not None else None
    return of_certificate(der) if der else None


def same(first, second):
    """True when two fingerprints (in any of the accepted spellings) are the same."""
    first, second = normalise(first), normalise(second)
    return bool(first and second) and hmac.compare_digest(first, second)
