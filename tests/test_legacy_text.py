"""Text from clients that don't send UTF-8 is read, not dropped."""
import unittest

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class NotUtf8(unittest.TestCase):
    def read(self, *chunks):
        client = make_client()
        return "".join(client.decode_received(chunk) for chunk in chunks)

    def test_windows_1252_bytes_are_read(self):
        self.assertEqual(self.read(b"caf\xe9 \x93ok\x94 \x80\r\n"), "café “ok” €\r\n")

    def test_utf8_is_unchanged_even_when_cut_between_reads(self):
        data = "café 😀\r\n".encode()
        for cut in range(len(data)):
            self.assertEqual(self.read(data[:cut], data[cut:]), "café 😀\r\n", cut)

    def test_both_on_one_connection_and_an_old_byte_at_the_end_of_a_read(self):
        self.assertEqual(self.read("né ".encode() + b"n\xe9", b" z\r\n"), "né né z\r\n")

    def test_a_byte_with_no_character_is_dropped(self):
        self.assertEqual(self.read(b"a\x81b"), "ab")


if __name__ == "__main__":
    unittest.main()
