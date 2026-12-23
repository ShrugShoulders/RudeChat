import asyncio
import socket
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_capabilities import make_client, RudeChatClient
from rudechat4.Util.proxy import ProxyError, check_proxy_settings, connect_through_proxy


class FakeProxy:
    """A one-connection proxy on localhost that records what the client asked for."""

    def __init__(self, kind, require_login=None, socks_reply=0, http_status="200 Connection established"):
        self.kind = kind
        self.require_login = require_login
        self.socks_reply = socks_reply
        self.http_status = http_status
        self.request = None
        self.login = None
        self.methods = None
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def recv(self, conn, count):
        data = b""
        while len(data) < count:
            chunk = conn.recv(count - len(data))
            if not chunk:
                raise EOFError
            data += chunk
        return data

    def run(self):
        conn, _ = self.server.accept()
        try:
            (self.socks if self.kind == "socks5" else self.http)(conn)
            # The tunnel: send a line the way an IRC server would, then echo one line back.
            conn.sendall(b":irc NOTICE * :hello\r\n")
            conn.settimeout(5)
            data = conn.recv(100)
            conn.sendall(b"echo " + data)
        except (EOFError, OSError):
            pass
        finally:
            conn.close()
            self.server.close()

    def socks(self, conn):
        _, count = self.recv(conn, 2)
        self.methods = list(self.recv(conn, count))
        if self.require_login is not None:
            if 2 not in self.methods:
                conn.sendall(b"\x05\xff")
                return
            conn.sendall(b"\x05\x02")
            self.recv(conn, 1)
            user = self.recv(conn, self.recv(conn, 1)[0]).decode()
            secret = self.recv(conn, self.recv(conn, 1)[0]).decode()
            self.login = (user, secret)
            if self.login != self.require_login:
                conn.sendall(b"\x01\x01")
                raise EOFError
            conn.sendall(b"\x01\x00")
        else:
            conn.sendall(b"\x05\x00")
        head = self.recv(conn, 4)
        kind = head[3]
        if kind == 3:
            name = self.recv(conn, self.recv(conn, 1)[0]).decode()
        elif kind == 1:
            name = socket.inet_ntoa(self.recv(conn, 4))
        else:
            name = socket.inet_ntop(socket.AF_INET6, self.recv(conn, 16))
        port = int.from_bytes(self.recv(conn, 2), "big")
        self.request = (kind, name, port)
        conn.sendall(bytes([5, self.socks_reply, 0, 1]) + b"\x00\x00\x00\x00\x00\x00")
        if self.socks_reply:
            raise EOFError

    def http(self, conn):
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += self.recv(conn, 1)
        self.request = head.decode()
        conn.sendall(f"HTTP/1.1 {self.http_status}\r\nServer: fake\r\n\r\n".encode())
        if not self.http_status.startswith("2"):
            raise EOFError


def tunnel(proxy_type, proxy, host="irc.example.net", port=6667, **login):
    return connect_through_proxy(proxy_type, "127.0.0.1", proxy.port, host, port, timeout=5, **login)


class Socks5(unittest.TestCase):
    def test_name_is_sent_to_the_proxy_to_resolve(self):
        proxy = FakeProxy("socks5")
        sock = tunnel("socks5", proxy, host="abcdefgh.onion", port=6697)
        self.addCleanup(sock.close)
        self.assertEqual(proxy.request, (3, "abcdefgh.onion", 6697))
        self.assertEqual(proxy.methods, [0])

    def test_a_name_idna_cannot_encode_is_a_proxy_error(self):
        proxy = FakeProxy("socks5")
        for host in ("irc..example.com", "a" * 64 + ".example.com"):
            with self.assertRaisesRegex(ProxyError, "could not be asked"):
                tunnel("socks5", proxy, host=host)
            proxy = FakeProxy("socks5")

    def test_ip_literals_go_as_addresses(self):
        proxy = FakeProxy("socks5")
        tunnel("socks5", proxy, host="192.0.2.7").close()
        self.assertEqual(proxy.request, (1, "192.0.2.7", 6667))
        proxy = FakeProxy("socks5")
        tunnel("socks5", proxy, host="2001:db8::1").close()
        self.assertEqual(proxy.request, (4, "2001:db8::1", 6667))

    def test_tunnel_carries_data_both_ways(self):
        proxy = FakeProxy("socks5")
        sock = tunnel("socks5", proxy)
        self.addCleanup(sock.close)
        self.assertEqual(sock.recv(100), b":irc NOTICE * :hello\r\n")
        sock.sendall(b"NICK x\r\n")
        self.assertEqual(sock.recv(100), b"echo NICK x\r\n")

    def test_login_is_offered_and_sent(self):
        proxy = FakeProxy("socks5", require_login=("circuit1", "pw"))
        tunnel("socks5", proxy, username="circuit1", password="pw").close()
        self.assertEqual(proxy.methods, [0, 2])
        self.assertEqual(proxy.login, ("circuit1", "pw"))

    def test_wrong_login_is_reported(self):
        proxy = FakeProxy("socks5", require_login=("a", "b"))
        with self.assertRaisesRegex(ProxyError, "rejected the username"):
            tunnel("socks5", proxy, username="a", password="nope")

    def test_proxy_that_needs_a_login_when_none_is_set(self):
        proxy = FakeProxy("socks5", require_login=("a", "b"))
        with self.assertRaisesRegex(ProxyError, "username and password"):
            tunnel("socks5", proxy)

    def test_refusals_say_why(self):
        proxy = FakeProxy("socks5", socks_reply=5)
        with self.assertRaisesRegex(ProxyError, "connection refused by the server"):
            tunnel("socks5", proxy)
        proxy = FakeProxy("socks5", socks_reply=4)
        with self.assertRaisesRegex(ProxyError, "host unreachable"):
            tunnel("socks5", proxy)

    def test_dead_proxy_is_a_proxy_error(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.close()
        with self.assertRaisesRegex(ProxyError, "Could not reach the SOCKS5 proxy"):
            connect_through_proxy("socks5", "127.0.0.1", port, "irc.example.net", 6667, timeout=2)

    def test_not_a_socks_proxy(self):
        proxy = FakeProxy("http")  # answers a SOCKS greeting with nothing useful
        with self.assertRaises(ProxyError):
            tunnel("socks5", proxy)


class HttpConnect(unittest.TestCase):
    def test_connect_request(self):
        proxy = FakeProxy("http")
        sock = tunnel("http", proxy, host="irc.example.net", port=6697)
        self.addCleanup(sock.close)
        self.assertTrue(proxy.request.startswith("CONNECT irc.example.net:6697 HTTP/1.1\r\n"))
        self.assertIn("Host: irc.example.net:6697\r\n", proxy.request)
        self.assertNotIn("Proxy-Authorization", proxy.request)

    def test_nothing_after_the_headers_is_lost(self):
        proxy = FakeProxy("http")
        sock = tunnel("http", proxy)
        self.addCleanup(sock.close)
        self.assertEqual(sock.recv(100), b":irc NOTICE * :hello\r\n")

    def test_login_is_basic_auth(self):
        proxy = FakeProxy("http")
        tunnel("http", proxy, username="user", password="pw").close()
        self.assertIn("Proxy-Authorization: Basic dXNlcjpwdw==\r\n", proxy.request)

    def test_ipv6_literal_is_bracketed(self):
        proxy = FakeProxy("http")
        tunnel("http", proxy, host="2001:db8::1").close()
        self.assertIn("CONNECT [2001:db8::1]:6667 HTTP/1.1", proxy.request)

    def test_407_asks_for_a_login(self):
        proxy = FakeProxy("http", http_status="407 Proxy Authentication Required")
        with self.assertRaisesRegex(ProxyError, "username and password"):
            tunnel("http", proxy)

    def test_other_refusals_show_the_status(self):
        proxy = FakeProxy("http", http_status="403 Forbidden")
        with self.assertRaisesRegex(ProxyError, "403 Forbidden"):
            tunnel("http", proxy)

    def test_line_breaks_cannot_inject_headers(self):
        proxy = FakeProxy("http")
        with self.assertRaisesRegex(ProxyError, "line breaks"):
            tunnel("http", proxy, username="a\r\nX-Evil: 1", password="b")


class Settings(unittest.TestCase):
    def test_valid(self):
        self.assertIsNone(check_proxy_settings("none", "", 0))
        self.assertIsNone(check_proxy_settings("socks5", "127.0.0.1", 9050))
        self.assertIsNone(check_proxy_settings("http", "proxy.example", 3128))

    def test_invalid(self):
        self.assertIn("proxy_type", check_proxy_settings("socks4", "h", 1))
        self.assertIn("proxy_host", check_proxy_settings("socks5", " ", 9050))
        self.assertIn("proxy_port", check_proxy_settings("http", "h", 0))


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class ClientConnect(unittest.TestCase):
    def client(self, proxy, proxy_type, **settings):
        client = make_client(ssl_enabled=False, ignore_cert=False, server="irc.example.net", port=6667,
                             server_password=None, znc_password=None, proxy_type=proxy_type,
                             proxy_host="127.0.0.1", proxy_port=proxy.port if proxy else 1, **settings)
        client.sasl_cert_loaded = False
        client.writer = None

        async def close_connection():
            pass

        client.close_connection = close_connection
        return client

    def test_connection_goes_through_the_proxy(self):
        async def run():
            proxy = FakeProxy("socks5")
            client = self.client(proxy, "socks5")
            await client.connect_to_server("unused.rudeserver")
            line = await client.reader.readline()
            client.writer.close()
            return proxy.request, line

        request, line = asyncio.run(run())
        self.assertEqual(request, (3, "irc.example.net", 6667))
        self.assertEqual(line, b":irc NOTICE * :hello\r\n")

    def test_dead_proxy_never_falls_back_to_a_direct_connection(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.close()

        async def run():
            client = self.client(None, "socks5")
            client.proxy_port = port
            direct = []

            async def fake_open(*args, **kwargs):
                direct.append(args)
                return object(), object()

            original = asyncio.open_connection
            asyncio.open_connection = fake_open
            try:
                with self.assertRaises(ConnectionError) as ctx:
                    await client.connect_to_server("unused.rudeserver")
            finally:
                asyncio.open_connection = original
            return direct, str(ctx.exception)

        direct, message = asyncio.run(run())
        self.assertEqual(direct, [])
        self.assertIn("Could not reach the SOCKS5 proxy", message)

    def test_upload_uses_the_proxy(self):
        # Answer the CONNECT, then stop. The upload fails, but it must have gone through the proxy.
        proxy = FakeProxy("http")
        client = self.client(proxy, "http")
        client.UPLOAD_URL = "http://paste.example/api/v1/paste"
        client.UPLOAD_TIMEOUT = (2, 2)
        with self.assertRaises(Exception):
            client.post_json_through_proxy(client.UPLOAD_URL, {"a": 1})
        self.assertTrue(proxy.request.startswith("CONNECT paste.example:80 HTTP/1.1"))


if __name__ == "__main__":
    unittest.main()
