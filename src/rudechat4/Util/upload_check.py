"""What to tell the user before a file is sent to the paste service."""

import os
import urllib.parse

from rudechat4.global_variables import G_CONFIG_DIR

# File names and endings that usually hold secrets.
SECRET_SUFFIXES = (".rudeserver", ".pem", ".key", ".p12", ".pfx", ".kdbx", ".ppk", ".keystore")
SECRET_NAMES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".env", ".netrc", ".npmrc", ".pgpass",
                "credentials", "known_hosts", "authorized_keys", "shadow", "passwd")


def looks_secret(path):
    """True when the file name suggests keys, passwords or tokens, or the file is in the config folder."""
    if os.path.abspath(path).startswith(os.path.abspath(G_CONFIG_DIR) + os.sep):
        return True  # settings.json and its copies hold server passwords
    name = os.path.basename(path).lower()
    if name in SECRET_NAMES or name.startswith(".env."):
        return True
    return name.endswith(SECRET_SUFFIXES)


def human_size(size):
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size} bytes" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024


def upload_question(path, url, expiry="1 day", channel=None):
    """Return the text of the confirmation: what leaves the machine, where, and for how long."""
    host = urllib.parse.urlsplit(url).hostname or url
    try:
        size = human_size(os.path.getsize(path))
    except OSError:
        size = "unknown size"
    lines = [
        f"Send {os.path.basename(path)} ({size}) to {host}?",
        "",
        f"The whole file is uploaded as a public paste. Anyone with the link can read it, and it stays up for {expiry}. "
        f"The link is then posted in {channel or 'the current channel'}.",
    ]
    if looks_secret(path):
        lines += ["", "This file name suggests it holds passwords or keys."]
    return "\n".join(lines)
