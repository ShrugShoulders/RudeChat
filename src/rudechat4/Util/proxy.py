"""Connect to a server through a SOCKS5 or HTTP CONNECT proxy.

The proxy is asked to open the connection to the server by name, so the name is
never looked up on this machine. That is what Tor needs, and it keeps DNS queries
from leaking. TLS is not touched here. The caller wraps the returned socket after
the tunnel is up, so certificates and SASL work the same as without a proxy.

``connect_through_proxy`` blocks. Call it from a worker thread in async code.
"""

from rudechat4.Util.digits import is_digits
import base64
import ipaddress
import socket

PROXY_NONE = 'none'
PROXY_TYPES = (PROXY_NONE, 'socks5', 'http')

_SOCKS_REPLIES = {
    1: 'general proxy failure',
    2: 'connection not allowed by the proxy rules',
    3: 'network unreachable',
    4: 'host unreachable',
    5: 'connection refused by the server',
    6: 'TTL expired',
    7: 'command not supported',
    8: 'address type not supported',
}

_MAX_HEADER_BYTES = 16384


class ProxyError(OSError):
    """The proxy could not be reached or would not open the connection."""


def check_proxy_settings(proxy_type, host, port):
    """Return a problem description for a bad proxy setup, or None when it is usable."""
    if proxy_type not in PROXY_TYPES:
        return f"proxy_type must be one of: {', '.join(PROXY_TYPES)}."
    if proxy_type == PROXY_NONE:
        return None
    if not (host or '').strip():
        return "proxy_host is empty."
    if not 1 <= port <= 65535:
        return "proxy_port must be from 1 to 65535."
    return None


def connect_through_proxy(proxy_type, proxy_host, proxy_port, host, port,
                          username=None, password=None, timeout=30):
    """Open a tunnel to ``host:port`` through the proxy and return the connected socket.

    Raises ProxyError (an OSError) on any failure. The socket is closed first.
    """
    if proxy_type not in PROXY_TYPES or proxy_type == PROXY_NONE:
        raise ProxyError(f"Unknown proxy type: {proxy_type!r}.")
    label = f"{'SOCKS5' if proxy_type == 'socks5' else 'HTTP'} proxy {proxy_host}:{proxy_port}"
    try:
        sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    except OSError as e:
        raise ProxyError(f"Could not reach the {label} ({e}).") from e

    try:
        sock.settimeout(timeout)
        if proxy_type == 'socks5':
            _socks5(sock, host, port, username, password, label)
        else:
            _http_connect(sock, host, port, username, password, label)
    except ProxyError:
        sock.close()
        raise
    except OSError as e:
        sock.close()
        raise ProxyError(f"The {label} failed during the handshake ({e}).") from e
    except ValueError as e:  # A name IDNA can't encode, for one
        sock.close()
        raise ProxyError(f"The {label} could not be asked to connect to {host!r}: {e}.") from e
    return sock


def _read_exactly(sock, count, label):
    data = b''
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ProxyError(f"The {label} closed the connection during the handshake.")
        data += chunk
    return data


def _socks5(sock, host, port, username, password, label):
    use_login = bool(username or password)
    methods = b'\x00\x02' if use_login else b'\x00'
    sock.sendall(b'\x05' + bytes([len(methods)]) + methods)

    version, method = _read_exactly(sock, 2, label)
    if version != 5:
        raise ProxyError(f"The {label} did not answer as a SOCKS5 proxy.")
    if method == 0xFF:
        raise ProxyError(f"The {label} accepts none of the login methods offered."
                         + ("" if use_login else " It may need a username and password."))
    if method == 2:
        if not use_login:
            raise ProxyError(f"The {label} wants a username and password and none is set.")
        user, secret = (username or '').encode('utf-8'), (password or '').encode('utf-8')
        if len(user) > 255 or len(secret) > 255:
            raise ProxyError("The proxy username and password must each be 255 bytes or fewer.")
        sock.sendall(b'\x01' + bytes([len(user)]) + user + bytes([len(secret)]) + secret)
        _, status = _read_exactly(sock, 2, label)
        if status != 0:
            raise ProxyError(f"The {label} rejected the username or password.")
    elif method != 0:
        raise ProxyError(f"The {label} chose a login method this client does not support.")

    request = b'\x05\x01\x00' + _socks5_address(host) + port.to_bytes(2, 'big')
    sock.sendall(request)

    version, reply, _, address_type = _read_exactly(sock, 4, label)
    if version != 5:
        raise ProxyError(f"The {label} did not answer as a SOCKS5 proxy.")
    if reply != 0:
        reason = _SOCKS_REPLIES.get(reply, f"error code {reply}")
        raise ProxyError(f"The {label} could not connect to {host}:{port}: {reason}.")
    if address_type == 1:
        _read_exactly(sock, 4 + 2, label)
    elif address_type == 4:
        _read_exactly(sock, 16 + 2, label)
    elif address_type == 3:
        length = _read_exactly(sock, 1, label)[0]
        _read_exactly(sock, length + 2, label)
    else:
        raise ProxyError(f"The {label} sent an address type this client does not know.")


def _socks5_address(host):
    """Encode the target. An IP literal goes as an address, anything else as a name for the proxy to resolve."""
    try:
        ip = ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        name = host.encode('idna')
        if not 0 < len(name) <= 255:
            raise ProxyError(f"The server name {host!r} is not a valid host name.")
        return b'\x03' + bytes([len(name)]) + name
    return (b'\x01' if ip.version == 4 else b'\x04') + ip.packed


def _http_connect(sock, host, port, username, password, label):
    for text in (host, username or '', password or ''):
        if '\r' in text or '\n' in text:
            raise ProxyError("The server name and proxy login cannot contain line breaks.")
    if ':' in host and not host.startswith('['):
        host = f'[{host}]'
    target = f'{host}:{port}'
    lines = [f'CONNECT {target} HTTP/1.1', f'Host: {target}']
    if username or password:
        token = base64.b64encode(f'{username or ""}:{password or ""}'.encode('utf-8')).decode('ascii')
        lines.append(f'Proxy-Authorization: Basic {token}')
    sock.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode('ascii'))

    # Read one byte at a time so nothing after the headers is consumed.
    response = b''
    while not response.endswith(b'\r\n\r\n'):
        if len(response) > _MAX_HEADER_BYTES:
            raise ProxyError(f"The {label} sent too long a reply.")
        chunk = sock.recv(1)
        if not chunk:
            raise ProxyError(f"The {label} closed the connection during the handshake.")
        response += chunk

    status_line = response.split(b'\r\n', 1)[0].decode('latin-1')
    parts = status_line.split(None, 2)
    if len(parts) < 2 or not parts[0].startswith('HTTP/') or not is_digits(parts[1]):
        raise ProxyError(f"The {label} did not answer as an HTTP proxy.")
    code = int(parts[1])
    if code == 407:
        raise ProxyError(f"The {label} needs a valid username and password.")
    if not 200 <= code < 300:
        raise ProxyError(f"The {label} refused to connect to {target}: {status_line}.")
